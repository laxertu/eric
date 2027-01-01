"""The storage and the queue shown in the persistence tutorial are what users copy: they must satisfy the contracts."""
import asyncio
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.contracts.queue import QueueContract
from eric_sse.contracts.reliable_queue import ReliableQueueContract
from eric_sse.contracts.repository import ChannelRepositoryContract
from eric_sse.exception import NoMessagesException
from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import ReliableQueue
from examples.tutorial_kv_storage import SqliteQueue, SqliteStorage, connect


class Database:
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db_path = str(Path(directory.name) / 'eric.db')

    def channel_data(self) -> dict:
        return {'retry_timeout_milliseconds': 10}


class SqliteRepositoryTestCase(Database, ChannelRepositoryContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, SqliteStorage(self.db_path)).queues(lambda: SqliteQueue(self.db_path))


class SqliteQueueTestCase(Database, QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, SqliteStorage(self.db_path)).queues(lambda: SqliteQueue(self.db_path))


class SqliteReliableQueueTestCase(Database, ReliableQueueContract, IsolatedAsyncioTestCase):
    def create_builder(self, visibility_timeout: float | None) -> ChannelRepositoryBuilder:
        storage = SqliteStorage(self.db_path)
        return ChannelRepositoryBuilder(SSEChannel, storage).queues(lambda: ReliableQueue(
            SqliteQueue(self.db_path), visibility_timeout=visibility_timeout, in_flight=SqliteStorage(f'{self.db_path}.in_flight')
        ))


class SlowThreads:
    """Threads of a busy machine: **started** tells that one is running, and **go_on** lets it end."""
    def __init__(self):
        self.started, self.go_on = threading.Event(), threading.Event()

    def pause(self):
        self.started.set()
        self.go_on.wait(2)


class CancellationsTestCase(Database, IsolatedAsyncioTestCase):
    """Threads go on after their task is cancelled."""

    async def test_a_message_taken_by_a_cancelled_pop_goes_back_to_its_place(self):
        for cancellations in (1, 3):
            with self.subTest(cancellations=cancellations):
                threads = SlowThreads()

                class Queue(SqliteQueue):
                    def _take(self):
                        row = super()._take()
                        threads.pause()
                        return row

                queue = Queue(self.db_path)
                await queue.push(Message(msg_type='first'))
                await queue.push(Message(msg_type='second'))
                popping = asyncio.create_task(queue.pop())
                await asyncio.to_thread(threads.started.wait, 2)

                for _ in range(cancellations):
                    popping.cancel()
                    await asyncio.sleep(0.01)
                threads.go_on.set()
                await asyncio.wait([popping])

                self.assertTrue(popping.cancelled())
                self.assertEqual(['first', 'second'], [(await queue.pop()).type for _ in range(2)])

    async def test_a_channel_deleted_after_a_cancelled_persist_leaves_nothing_in_the_database(self):
        threads = SlowThreads()
        repository = ChannelRepositoryBuilder(SSEChannel, SqliteStorage(self.db_path)).build()
        channel = repository.create({})

        def slow_connect(db_path):
            if not threads.started.is_set():
                threads.pause()
            return connect(db_path)

        with patch('examples.tutorial_kv_storage.connect', slow_connect):
            persisting = asyncio.create_task(repository.persist(channel))
            await asyncio.to_thread(threads.started.wait, 2)
            persisting.cancel()
            deleting = asyncio.create_task(repository.delete(channel.id))
            await asyncio.wait([deleting], timeout=0.1)
            threads.go_on.set()
            await deleting
            await asyncio.wait([persisting])

        await asyncio.sleep(0.05)
        self.assertEqual([], await repository.load_ids())


class ShutDownTestCase(Database, TestCase):

    def test_a_message_being_taken_when_the_application_shuts_down_is_there_once_after_a_restart(self):
        for left_before in (True, False):
            with self.subTest(client_left_before=left_before):
                threads = SlowThreads()

                class Queue(SqliteQueue):
                    def _take(self):
                        row = super()._take()
                        threads.pause()
                        return row

                queue = Queue(self.db_path)

                async def shut_down():
                    await queue.push(Message(msg_type='test'))
                    popping = asyncio.create_task(queue.pop())
                    await asyncio.to_thread(threads.started.wait, 2)
                    if left_before:
                        popping.cancel()
                        await asyncio.sleep(0.01)
                    threading.Timer(0.05, threads.go_on.set).start()

                async def restart():
                    return (await queue.pop()).type, await self.is_empty(queue)

                asyncio.run(shut_down())
                self.assertEqual(('test', True), asyncio.run(restart()))

    @staticmethod
    async def is_empty(queue: SqliteQueue) -> bool:
        try:
            await queue.pop()
        except NoMessagesException:
            return True
        return False
