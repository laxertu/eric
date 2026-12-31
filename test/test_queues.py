import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.contracts.queue import QueueContract
from eric_sse.exception import NoMessagesException
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import ReliableQueue
from eric_sse.queues import InMemoryQueue, Queue


class MinimalQueue(Queue):
    """Implements only the abstract methods, like a third party backend."""
    def __init__(self):
        self.inner = InMemoryQueue()

    async def pop(self, timeout: float = 0) -> MessageContract:
        return await self.inner.pop(timeout)

    async def push(self, message: MessageContract) -> None:
        await self.inner.push(message)


class InMemoryQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(InMemoryQueue)

    def channel_data(self) -> dict:
        return {}


class MinimalQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(MinimalQueue)

    def channel_data(self) -> dict:
        return {}


class ReliableQueueAsPlainQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(ReliableQueue)

    def channel_data(self) -> dict:
        return {}


class ReliableQueueOnMinimalQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(lambda: ReliableQueue(MinimalQueue()))

    def channel_data(self) -> dict:
        return {}


class InMemoryQueueRacesTestCase(IsolatedAsyncioTestCase):
    """A message and the end of the wait can come together: the message is delivered or stays in the queue."""

    async def test_a_message_that_arrives_as_the_wait_is_cancelled_stays_in_the_queue(self):
        for cancel_first in (True, False):
            queue = InMemoryQueue()
            waiting = asyncio.create_task(queue.pop(1))
            await asyncio.sleep(0.01)

            if cancel_first:
                waiting.cancel()
            await queue.push(Message(msg_type='test'))
            waiting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiting

            self.assertEqual('test', (await queue.pop()).type)

    async def test_no_message_is_lost_or_repeated_when_waits_time_out_all_the_time(self):
        queue = InMemoryQueue()
        sent = [str(i) for i in range(200)]

        async def produce():
            for msg_type in sent:
                await asyncio.sleep(0.001)
                await queue.push(Message(msg_type=msg_type))

        producing = asyncio.create_task(produce())
        received = []
        while len(received) < len(sent):
            try:
                received.append((await queue.pop(0.001)).type)
            except NoMessagesException:
                pass
        await producing

        self.assertEqual(sent, received)


class SuccessiveEventLoopsTestCase(TestCase):

    def test_messages_and_waits_go_on_in_another_event_loop(self):
        queue = InMemoryQueue()

        async def leave_a_wait_and_a_message():
            asyncio.create_task(queue.pop(1))
            await asyncio.sleep(0.01)

        asyncio.run(leave_a_wait_and_a_message())
        asyncio.run(queue.push(Message(msg_type='first')))

        async def receive_two():
            first = await queue.pop(1)
            waiting = asyncio.create_task(queue.pop(1))
            await asyncio.sleep(0.01)
            await queue.push(Message(msg_type='second'))
            return first.type, (await waiting).type

        self.assertEqual(('first', 'second'), asyncio.run(receive_two()))

    def test_a_wait_abandoned_with_its_event_loop_does_not_prevent_pushes(self):
        queue = InMemoryQueue()
        loop = asyncio.new_event_loop()
        waiting = loop.create_task(queue.pop(1))
        loop.run_until_complete(asyncio.sleep(0.01))
        loop.close()  # Without cancelling what is running

        asyncio.run(queue.push(Message(msg_type='test')))

        self.assertEqual('test', asyncio.run(queue.pop()).type)
        self.assertFalse(waiting.done())
        waiting._log_destroy_pending = False
