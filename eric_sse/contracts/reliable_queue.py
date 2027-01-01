import asyncio
import time
from abc import abstractmethod
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.connection import Connection
from eric_sse.entities import AbstractChannel
from eric_sse.contracts.base import AsyncContract
from eric_sse.exception import NoMessagesException
from eric_sse.message import Message
from eric_sse.queue_patterns import ReliableMessage
from eric_sse.repository import ChannelRepository


class ReliableQueueContract(AsyncContract):
    """
    Use cases every :class:`~eric_sse.queue_patterns.ReliableQueue` setup has to satisfy, whatever its inner queue
    and in-flight storage.

    The fixture is a :class:`~eric_sse.builder.ChannelRepositoryBuilder` whose queues are reliable queues with the
    given visibility timeout::

        class RedisReliableQueueTestCase(ReliableQueueContract, IsolatedAsyncioTestCase):
            def create_builder(self, visibility_timeout):
                return ChannelRepositoryBuilder(SSEChannel, RedisStorage()).queues(
                    lambda: ReliableQueue(RedisQueue(), visibility_timeout=visibility_timeout, in_flight=RedisStorage())
                )

            def channel_data(self):
                return {}

    Concrete classes must be ``IsolatedAsyncioTestCase``, as some use cases are async.
    Not a ``TestCase`` itself, so the abstract class is not collected.
    """

    @abstractmethod
    def create_builder(self, visibility_timeout: float | None) -> ChannelRepositoryBuilder:
        """Returns the builder under test, creating reliable queues with **visibility_timeout**."""
        pass

    @abstractmethod
    def channel_data(self) -> dict:
        """Returns the data passed to the built repository's ``create``, see ``ChannelRepositoryContract``."""
        pass

    def _subscribe(self, visibility_timeout: float | None = 30.0) -> tuple[ChannelRepository, AbstractChannel, Connection]:
        repository = self.create_builder(visibility_timeout).build()
        channel = repository.create(self.channel_data())
        connection = channel.add_connection()
        connection.listener.start()
        return repository, channel, connection

    async def test_delivered_message_stays_in_flight_until_acknowledged(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe()
        await channel.dispatch(connection.id, Message(msg_type='test', msg_payload='hello'))

        msg = await channel.wait_next(connection.id, 0)

        self.assertIsInstance(msg, ReliableMessage)
        self.assertEqual(('test', 'hello', 1), (msg.type, msg.payload, msg.deliveries))
        self.assertEqual([msg.id], [m.id for m in await connection.queue.in_flight()])
        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0)

    async def test_acknowledged_message_is_never_delivered_again(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=0)
        queue = connection.queue
        await channel.dispatch(connection.id, Message(msg_type='test'))
        msg = await channel.wait_next(connection.id, 0)

        self.assertTrue(await queue.ack(msg.id))

        self.assertFalse(await queue.ack(msg.id))
        self.assertEqual([], await queue.in_flight())
        self.assertEqual(0, await queue.requeue_expired())
        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0)

    async def test_rejected_message_is_delivered_again_after_waiting_ones(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe()
        queue = connection.queue
        await channel.dispatch(connection.id, Message(msg_type='first'))
        await channel.dispatch(connection.id, Message(msg_type='second'))
        first = await channel.wait_next(connection.id, 0)

        self.assertTrue(await queue.nack(first.id))

        self.assertFalse(await queue.nack(first.id))
        self.assertEqual('second', (await channel.wait_next(connection.id, 0)).type)
        redelivered = await channel.wait_next(connection.id, 0)
        self.assertEqual((first.id, 'first', 2), (redelivered.id, redelivered.type, redelivered.deliveries))

    async def test_unknown_messages_cannot_be_acknowledged_or_rejected(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe()
        queue = connection.queue

        self.assertFalse(await queue.ack('unknown'))
        self.assertFalse(await queue.nack('unknown'))

    async def test_message_not_acknowledged_in_time_is_delivered_again(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=0.01)
        await channel.dispatch(connection.id, Message(msg_type='test'))
        msg = await channel.wait_next(connection.id, 0)

        time.sleep(0.02)

        redelivered = await channel.wait_next(connection.id, 0)
        self.assertEqual((msg.id, 2), (redelivered.id, redelivered.deliveries))

    async def test_late_acknowledgement_does_not_cancel_redelivery(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=0.01)
        queue = connection.queue
        await channel.dispatch(connection.id, Message(msg_type='test'))
        msg = await channel.wait_next(connection.id, 0)
        time.sleep(0.02)

        self.assertEqual(1, await queue.requeue_expired())

        self.assertFalse(await queue.ack(msg.id))
        self.assertEqual(msg.id, (await channel.wait_next(connection.id, 0)).id)

    async def test_message_within_visibility_timeout_stays_in_flight(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=60)
        queue = connection.queue
        await channel.dispatch(connection.id, Message(msg_type='test'))
        await channel.wait_next(connection.id, 0)

        self.assertEqual(0, await queue.requeue_expired())
        self.assertEqual(1, len(await queue.in_flight()))

    async def test_without_visibility_timeout_only_rejection_redelivers(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=None)
        queue = connection.queue
        await channel.dispatch(connection.id, Message(msg_type='test'))
        msg = await channel.wait_next(connection.id, 0)

        self.assertEqual(0, await queue.requeue_expired())

        self.assertTrue(await queue.nack(msg.id))
        self.assertEqual(msg.id, (await channel.wait_next(connection.id, 0)).id)

    async def test_waiting_listener_receives_message_dispatched_later(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe()
        waiting = asyncio.create_task(channel.wait_next(connection.id, timeout=1))
        await asyncio.sleep(0)
        await channel.dispatch(connection.id, Message(msg_type='test'))

        msg = await waiting

        self.assertEqual(('test', 1), (msg.type, msg.deliveries))
        self.assertEqual([msg.id], [m.id for m in await connection.queue.in_flight()])

    async def test_waiting_listener_receives_message_not_acknowledged_in_time(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        _, channel, connection = self._subscribe(visibility_timeout=0.01)
        await channel.dispatch(connection.id, Message(msg_type='test'))
        msg = await channel.wait_next(connection.id, timeout=1)
        await asyncio.sleep(0.02)

        self.assertEqual(msg.id, (await channel.wait_next(connection.id, timeout=1)).id)

    async def test_messages_in_flight_and_waiting_survive_reload(self: 'ReliableQueueContract | IsolatedAsyncioTestCase'):
        repository, channel, connection = self._subscribe()
        await channel.dispatch(connection.id, Message(msg_type='first'))
        await channel.dispatch(connection.id, Message(msg_type='second'))
        first = await channel.wait_next(connection.id, 0)
        await repository.persist(channel)

        loaded = await repository.load_one(channel.id)
        loaded_connection = loaded.get_connection(connection.id)
        loaded_connection.listener.start()

        self.assertTrue(await loaded_connection.queue.ack(first.id))
        self.assertEqual('second', (await loaded.wait_next(connection.id, 0)).type)
