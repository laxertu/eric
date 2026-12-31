"""The storage and the queue shown in the persistence tutorial are what users copy: they must satisfy the contracts."""
import asyncio
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.contracts.queue import QueueContract
from eric_sse.contracts.reliable_queue import ReliableQueueContract
from eric_sse.contracts.repository import ChannelRepositoryContract
from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import ReliableQueue
from examples.tutorial_kv_storage import SqliteQueue, SqliteStorage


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


class CancelledPopTestCase(Database, IsolatedAsyncioTestCase):

    async def test_a_message_taken_by_the_thread_of_a_cancelled_pop_goes_back_to_its_place(self):
        taken, go_on = threading.Event(), threading.Event()

        class SlowQueue(SqliteQueue):
            def _take(self):
                row = super()._take()
                taken.set()
                go_on.wait(2)
                return row

        queue = SlowQueue(self.db_path)
        await queue.push(Message(msg_type='first'))
        await queue.push(Message(msg_type='second'))
        popping = asyncio.create_task(queue.pop())
        await asyncio.to_thread(taken.wait, 2)

        popping.cancel()
        await asyncio.sleep(0.01)
        go_on.set()
        with self.assertRaises(asyncio.CancelledError):
            await popping

        self.assertEqual(['first', 'second'], [(await queue.pop()).type for _ in range(2)])
