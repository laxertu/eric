"""Dispatching from async code, without blocking the event loop while the message is pushed."""
import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import IsolatedAsyncioTestCase

from eric_sse.connection import Connection
from eric_sse.exception import InvalidConnectionException, NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel
from eric_sse.profiling import ProfiledQueue
from eric_sse.queue_patterns import ReliableQueue
from eric_sse.queues import InMemoryQueue, Queue


class SlowQueue(Queue):
    """As a queue with a remote backend, that only implements the required methods."""
    def __init__(self):
        self.messages = []

    def push(self, message):
        time.sleep(0.1)
        self.messages.append(message)

    def pop(self, timeout=0):
        return self.messages.pop(0)


class ThreadRecordingQueue(InMemoryQueue):
    def __init__(self):
        super().__init__()
        self.pushed_from = None

    def push(self, message):
        self.pushed_from = threading.current_thread()
        super().push(message)


def connect(channel, queue) -> Connection:
    connection = Connection(listener=MessageQueueListener(), queue=queue)
    channel.register_connection(connection)
    connection.listener.start()
    return connection


class AsyncDispatch(IsolatedAsyncioTestCase):

    async def test_a_slow_push_does_not_block_the_event_loop(self):
        channel = SSEChannel()
        connection = connect(channel, SlowQueue())
        dispatching = asyncio.create_task(channel.dispatch_async(connection.id, Message(msg_type='test')))
        ticks = 0

        while not dispatching.done():
            await asyncio.sleep(0.01)
            ticks += 1

        self.assertGreater(ticks, 3)
        self.assertEqual('test', channel.deliver_next(connection.id).type)

    async def test_pushes_do_not_wait_for_the_threads_of_idle_streams(self):
        class SyncOnlyQueue(SlowQueue):
            def pop(self, timeout=0):
                time.sleep(timeout)
                raise NoMessagesException

        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(1))
        channel = SSEChannel()
        connection = connect(channel, SyncOnlyQueue())
        idle = asyncio.create_task(channel.wait_next(connection.id, 1))
        await asyncio.sleep(0.05)
        start = time.monotonic()

        await channel.dispatch_async(connection.id, Message(msg_type='test'))

        self.assertLess(time.monotonic() - start, 0.6)
        with self.assertRaises(NoMessagesException):
            await idle

    async def test_in_memory_pushes_do_not_use_threads(self):
        for wrap in (lambda queue: queue, lambda queue: ReliableQueue(queue=queue), ProfiledQueue):
            queue = ThreadRecordingQueue()
            channel = SSEChannel()
            connection = connect(channel, wrap(queue))

            await channel.dispatch_async(connection.id, Message(msg_type='test'))

            self.assertIs(threading.current_thread(), queue.pushed_from)
            self.assertEqual('test', channel.deliver_next(connection.id).type)

    async def test_the_hook_can_change_or_drop_the_message(self):
        class Channel(SSEChannel):
            def before_dispatch(self, connection_id, msg):
                return None if msg.type == 'drop' else Message(msg_type='changed')

        channel = Channel()
        connection = connect(channel, InMemoryQueue())

        await channel.dispatch_async(connection.id, Message(msg_type='drop'))
        await channel.dispatch_async(connection.id, Message(msg_type='test'))

        self.assertEqual('changed', channel.deliver_next(connection.id).type)

    async def test_unknown_connections_are_rejected(self):
        with self.assertRaises(InvalidConnectionException):
            await SSEChannel().dispatch_async('unknown', Message(msg_type='test'))

    async def test_pushes_are_profiled(self):
        queue = ProfiledQueue(InMemoryQueue())
        channel = SSEChannel()
        connection = connect(channel, queue)

        await channel.dispatch_async(connection.id, Message(msg_type='test'))

        self.assertEqual(1, queue.push_stats.calls)


class ChangingConnections(IsolatedAsyncioTestCase):

    async def test_connections_can_be_removed_while_looping_over_them(self):
        channel = SSEChannel()
        for _ in range(3):
            channel.add_connection()

        for connection in channel.get_connections():
            channel.remove_connection(connection.id)

        self.assertEqual([], list(channel.get_connections()))
