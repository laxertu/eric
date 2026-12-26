import asyncio
import threading
import time
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import ReliableQueue
from eric_sse.queues import InMemoryQueue, Queue
from eric_sse.contracts.queue import QueueContract


class SyncOnlyQueue(Queue):
    """A queue implementing only the abstract methods, like a third party backend."""
    def __init__(self):
        self.inner = InMemoryQueue()

    def pop(self, timeout: float = 0) -> MessageContract:
        return self.inner.pop(timeout)

    def push(self, message: MessageContract) -> None:
        self.inner.push(message)


class InMemoryQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(InMemoryQueue)

    def channel_data(self) -> dict:
        return {}


class SyncOnlyQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(SyncOnlyQueue)

    def channel_data(self) -> dict:
        return {}


class ReliableQueueAsPlainQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(ReliableQueue)

    def channel_data(self) -> dict:
        return {}


class ReliableQueueOnSyncOnlyQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(lambda: ReliableQueue(SyncOnlyQueue()))

    def channel_data(self) -> dict:
        return {}


class CancelledDefaultWaitTestCase(TestCase):
    """The default wait_pop() runs pop() in a thread, that goes on after the wait is cancelled."""

    def test_message_popped_just_before_the_cancellation_is_put_back(self):
        class SlowQueue(SyncOnlyQueue):
            def pop(self, timeout: float = 0) -> MessageContract:
                time.sleep(0.02)  # Or the wait could be over before it is cancelled
                return super().pop(timeout)

        queue = SlowQueue()
        queue.push(Message(msg_type='test'))

        async def cancel_with_the_message_on_its_way():
            waiting = asyncio.create_task(queue.wait_pop(1))
            await asyncio.sleep(0)  # The thread starts
            time.sleep(0.1)  # It pops the message, but the event loop is busy and can't hand it over
            waiting.cancel()
            await asyncio.wait([waiting])
            self.assertTrue(waiting.cancelled())

        asyncio.run(cancel_with_the_message_on_its_way())

        self.assertEqual('test', queue.pop().type)

    def test_message_popped_while_the_event_loop_shuts_down_is_put_back(self):
        queue = SyncOnlyQueue()

        async def end_while_waiting():
            waiting = asyncio.create_task(queue.wait_pop(1))
            await asyncio.sleep(0.05)
            threading.Timer(0.1, queue.push, args=(Message(msg_type='test'),)).start()
            return waiting  # Cancelled by asyncio.run(), that then waits for the thread

        asyncio.run(end_while_waiting())

        self.assertEqual('test', queue.pop().type)

    def test_message_that_cannot_be_put_back_is_logged(self):
        class ReadOnlyQueue(SyncOnlyQueue):
            def push(self, message: MessageContract) -> None:
                raise ConnectionError('backend down')

        queue = ReadOnlyQueue()

        async def cancel_then_receive():
            waiting = asyncio.create_task(queue.wait_pop(1))
            await asyncio.sleep(0.05)
            waiting.cancel()
            await asyncio.wait([waiting])
            queue.inner.push(Message(msg_type='test'))

        with self.assertLogs('eric_sse', level='ERROR') as logs:
            asyncio.run(cancel_then_receive())

        self.assertIn('backend down', logs.output[0])


class InMemoryQueueWakeUpRaceTestCase(IsolatedAsyncioTestCase):

    async def test_message_arrived_when_the_wait_times_out_is_delivered(self):
        # White box on purpose: this state, a message queued whose wake-up hasn't run yet when the timeout fires,
        # can't be produced deterministically through the public API.
        channel = ChannelRepositoryBuilder(SSEChannel).build().create({})
        connection = channel.add_connection()
        connection.listener.start()
        pending_push = connection.queue._InMemoryQueue__queue
        asyncio.get_running_loop().call_later(0.01, pending_push.put, Message(msg_type='late'))

        self.assertEqual('late', (await channel.wait_next(connection.id, 0.05)).type)
