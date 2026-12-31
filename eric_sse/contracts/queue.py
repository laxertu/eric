import asyncio
import threading
import time
from abc import abstractmethod
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.connection import Connection
from eric_sse.entities import AbstractChannel
from eric_sse.contracts.base import AsyncContract
from eric_sse.exception import NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message, MessageContract


class StopsAfterTwoMessages(MessageQueueListener):
    def __init__(self):
        super().__init__()
        self.received: list[str] = []

    async def on_message(self, msg: MessageContract) -> None:
        self.received.append(msg.type)
        if len(self.received) == 2:
            self.stop()


def dispatch_later(channel: AbstractChannel, delay: float, connection_id: str, *msg_types: str) -> asyncio.Task:
    """Dispatches messages from the event loop, one after the other, after **delay** seconds."""
    async def dispatch():
        await asyncio.sleep(delay)
        for msg_type in msg_types:
            await channel.dispatch(connection_id, Message(msg_type=msg_type))

    return asyncio.create_task(dispatch())


class QueueContract(AsyncContract):
    """
    Use cases every :class:`~eric_sse.queues.Queue` implementation has to satisfy.

    The fixture is a :class:`~eric_sse.builder.ChannelRepositoryBuilder` creating queues of the class under test::

        class RedisQueueTestCase(QueueContract, IsolatedAsyncioTestCase):
            def create_builder(self):
                return ChannelRepositoryBuilder(SSEChannel).queues(RedisQueue)

            def channel_data(self):
                return {}

    Not a ``TestCase`` itself, so the abstract class is not collected.
    """

    @abstractmethod
    def create_builder(self) -> ChannelRepositoryBuilder:
        """Returns the builder under test. Called once per test."""
        pass

    @abstractmethod
    def channel_data(self) -> dict:
        """Returns the data passed to the built repository's ``create``, see ``ChannelRepositoryContract``."""
        pass

    def _subscribe(self, builder: ChannelRepositoryBuilder | None = None) -> tuple[AbstractChannel, Connection]:
        builder = builder if builder is not None else self.create_builder()
        channel = builder.build().create(self.channel_data())
        connection = channel.add_connection()
        connection.listener.start()
        return channel, connection

    async def test_empty_queue_answers_immediately_without_a_timeout(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()

        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0)

    async def test_messages_are_delivered_in_dispatch_order(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        await channel.dispatch(connection.id, Message(msg_type='first'))
        await channel.dispatch(connection.id, Message(msg_type='second'))

        self.assertEqual('first', (await channel.wait_next(connection.id, 0)).type)
        self.assertEqual('second', (await channel.wait_next(connection.id, 0)).type)

    async def test_pop_waits_for_a_message_up_to_its_timeout(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        dispatching = dispatch_later(channel, 0.05, connection.id, 'late')

        self.assertEqual('late', (await connection.queue.pop(timeout=2)).type)
        await dispatching

        start = time.monotonic()
        with self.assertRaises(NoMessagesException):
            await connection.queue.pop(timeout=0.05)
        self.assertGreaterEqual(time.monotonic() - start, 0.05)

    async def test_waiting_returns_a_message_already_queued(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        await channel.dispatch(connection.id, Message(msg_type='queued'))

        self.assertEqual('queued', (await channel.wait_next(connection.id, 1)).type)

    async def test_waiting_receives_a_message_dispatched_from_the_event_loop(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        dispatching = dispatch_later(channel, 0.05, connection.id, 'late')
        start = time.monotonic()

        self.assertEqual('late', (await channel.wait_next(connection.id, 2)).type)
        self.assertLess(time.monotonic() - start, 1)  # Woken up by the message, not by the timeout
        await dispatching

    async def test_waiting_receives_a_message_dispatched_from_another_thread(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        loop = asyncio.get_running_loop()

        def dispatch():
            asyncio.run_coroutine_threadsafe(channel.dispatch(connection.id, Message(msg_type='late')), loop).result(2)

        threading.Timer(0.05, dispatch).start()
        start = time.monotonic()

        self.assertEqual('late', (await channel.wait_next(connection.id, 2)).type)
        self.assertLess(time.monotonic() - start, 1)  # Woken up by the message, not by the timeout

    async def test_waiting_gives_up_after_its_timeout(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()

        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0.05)

    async def test_consecutive_waits_receive_messages_in_order(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        dispatching = dispatch_later(channel, 0.05, connection.id, 'first', 'second')

        self.assertEqual('first', (await channel.wait_next(connection.id, 2)).type)
        self.assertEqual('second', (await channel.wait_next(connection.id, 2)).type)
        await dispatching
        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0.05)

    async def test_message_dispatched_after_a_timeout_is_kept_for_the_next_wait(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0.05)

        await channel.dispatch(connection.id, Message(msg_type='later'))

        self.assertEqual('later', (await channel.wait_next(connection.id, 1)).type)

    async def test_message_dispatched_after_a_cancelled_wait_is_not_lost(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        waiting = asyncio.create_task(channel.wait_next(connection.id, 1))
        await asyncio.sleep(0.05)
        waiting.cancel()  # As when a client disconnects
        with self.assertRaises(asyncio.CancelledError):
            await waiting

        await channel.dispatch(connection.id, Message(msg_type='later'))
        await asyncio.sleep(0.05)  # Time for the abandoned wait, if it's still running, to take the message

        self.assertEqual('later', (await channel.wait_next(connection.id, 2)).type)

    async def test_waiting_does_not_block_the_event_loop(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        waiting = asyncio.create_task(channel.wait_next(connection.id, 2))

        await asyncio.sleep(0.05)

        self.assertFalse(waiting.done())
        await channel.dispatch(connection.id, Message(msg_type='late'))
        self.assertEqual('late', (await waiting).type)

    async def test_stream_delivers_messages_dispatched_while_waiting(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe(self.create_builder().listeners(StopsAfterTwoMessages))
        dispatching = [
            dispatch_later(channel, 0.05, connection.id, 'first'),
            dispatch_later(channel, 0.1, connection.id, 'second'),
        ]

        events = [event async for event in channel.message_stream(connection.id)]
        await asyncio.gather(*dispatching)

        self.assertEqual(2, len(events))
        self.assertEqual(['first', 'second'], connection.listener.received)

    async def test_stream_ends_when_the_listener_stops_while_idle(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        channel.wait_timeout_seconds = 0.05
        asyncio.get_running_loop().call_later(0.05, connection.listener.stop)

        self.assertEqual([], [event async for event in channel.message_stream(connection.id)])

    async def test_broadcasts_reach_every_queue_in_order(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, first = self._subscribe()
        second = channel.add_connection()
        second.listener.start()

        await channel.dispatch(second.id, Message(msg_type='before'))
        await channel.broadcast(Message(msg_type='one'))
        await channel.broadcast(Message(msg_type='two'))

        self.assertEqual(['one', 'two'], [(await channel.wait_next(first.id, 0)).type for _ in range(2)])
        self.assertEqual(['before', 'one', 'two'], [(await channel.wait_next(second.id, 0)).type for _ in range(3)])

    async def test_messages_pushed_together_reach_their_queues_in_order(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, first = self._subscribe()
        second = channel.add_connection()
        second.listener.start()

        for msg_type in ('one', 'two'):
            errors = await type(first.queue).push_to_many([
                (first.queue, Message(msg_type=msg_type)), (second.queue, Message(msg_type=msg_type))
            ])
            self.assertEqual([None, None], errors)

        for connection in (first, second):
            self.assertEqual(['one', 'two'], [(await channel.wait_next(connection.id, 0)).type for _ in range(2)])

    async def test_waiting_receives_a_broadcast(self: 'QueueContract | IsolatedAsyncioTestCase'):
        channel, connection = self._subscribe()
        waiting = asyncio.create_task(channel.wait_next(connection.id, 2))
        await asyncio.sleep(0.05)
        start = time.monotonic()

        await channel.broadcast(Message(msg_type='late'))

        self.assertEqual('late', (await waiting).type)
        self.assertLess(time.monotonic() - start, 1)  # Woken up by the message, not by the timeout
