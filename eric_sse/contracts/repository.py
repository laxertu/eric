import asyncio
from abc import abstractmethod
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.entities import AbstractChannel
from eric_sse.contracts.base import AsyncContract
from eric_sse.exception import ItemNotFound, NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message
from eric_sse.repository import ChannelRepository


class ChannelRepositoryContract(AsyncContract):
    """
    Use cases every channel repository has to satisfy, whatever its storages or custom repositories.

    The fixture is a :class:`~eric_sse.builder.ChannelRepositoryBuilder`: to check a custom part, subclass this
    together with ``IsolatedAsyncioTestCase`` and return a builder configured with it::

        class RedisStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
            def create_builder(self):
                return ChannelRepositoryBuilder(SSEChannel, RedisStorage())

            def channel_data(self):
                return {'retry_timeout_milliseconds': 10}

    Not a ``TestCase`` itself, so the abstract class is not collected.
    """

    @abstractmethod
    def create_builder(self) -> ChannelRepositoryBuilder:
        """Returns the builder under test. Called once per test."""
        pass

    @abstractmethod
    def channel_data(self) -> dict:
        """
        Returns the data passed to the built repository's ``create`` to create a channel of the builder's
        channel class. Without ``channel_id``: tests that need a given id add it, the other ones need generated ids,
        so that each call creates a different channel.
        """
        pass

    def _create_channel(self, sut: ChannelRepository, channel_id: str | None = None) -> AbstractChannel:
        data = self.channel_data()
        if channel_id is not None:
            data = {**data, 'channel_id': channel_id}
        return sut.create(data)

    async def test_deleting_a_channel_deletes_all_its_connections(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        for _ in range(3):
            channel.add_connection()
        connection_ids = [connection.id for connection in channel.get_connections()]
        await sut.persist(channel)

        await sut.delete(channel.id)

        with self.assertRaises(ItemNotFound):
            await sut.load_one(channel.id)
        connections_repository = sut.connections_repository
        self.assertEqual([], list(await connections_repository.load_ids(channel_id=channel.id)))
        for connection_id in connection_ids:
            with self.assertRaises(ItemNotFound):
                await connections_repository.listeners_repository.load(connection_id)
            with self.assertRaises(ItemNotFound):
                await connections_repository.queues_repository.load(connection_id)

    async def test_persisted_connection_parts_are_returned_by_their_repositories(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        connections_repository = self.create_builder().build().connections_repository
        connection = connections_repository.create()
        await connection.queue.push(Message(msg_type='greeting', msg_payload='hello'))

        await connections_repository.persist(channel_id='channel', connection=connection)

        self.assertEqual(connection.id, (await connections_repository.load_one('channel', connection.id)).id)
        self.assertIsInstance(await connections_repository.listeners_repository.load(connection.id), type(connection.listener))
        message = await (await connections_repository.queues_repository.load(connection.id)).pop()
        self.assertEqual(('greeting', 'hello'), (message.type, message.payload))

    async def test_connections_removed_from_a_channel_are_deleted_on_persist(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        kept = channel.add_connection()
        removed = channel.add_connection()
        await sut.persist(channel)

        channel.remove_connection(removed.id)
        await sut.persist(channel)

        self.assertEqual([kept.id], [connection.id for connection in (await sut.load_one(channel.id)).get_connections()])
        connections_repository = sut.connections_repository
        with self.assertRaises(ItemNotFound):
            await connections_repository.listeners_repository.load(removed.id)
        with self.assertRaises(ItemNotFound):
            await connections_repository.queues_repository.load(removed.id)

    async def test_persisted_channels_are_returned_by_load_all_and_load_one(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel_ids = []
        for _ in range(2):
            channel = self._create_channel(sut)
            await sut.persist(channel)
            channel_ids.append(channel.id)

        self.assertCountEqual(channel_ids, [channel.id for channel in await sut.load_all()])
        for channel_id in channel_ids:
            self.assertEqual(channel_id, (await sut.load_one(channel_id)).id)

    async def test_channel_configuration_is_returned_after_reload(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        await sut.persist(channel)

        loaded = (await sut.load_one(channel.id)).to_dict()

        self.assertEqual(channel.to_dict(), loaded)
        self.assertEqual(self.channel_data(), {key: loaded[key] for key in self.channel_data()})

    async def test_deleting_a_channel_twice_does_not_fail(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        await sut.persist(channel)

        await sut.delete(channel.id)
        await sut.delete(channel.id)

        self.assertEqual([], list(await sut.load_all()))

    async def test_registered_listeners_are_returned_after_reload(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        listener = MessageQueueListener()
        connection = channel.register_listener(listener)
        await sut.persist(channel)

        loaded = await sut.load_one(channel.id)

        self.assertEqual([connection.id], [c.id for c in loaded.get_connections()])

    async def test_messages_are_kept_per_listener(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        recipient = channel.add_connection()
        other = channel.add_connection()
        await recipient.queue.push(Message(msg_type='greeting', msg_payload='hello'))
        await sut.persist(channel)

        queues = {connection.id: connection.queue for connection in (await sut.load_one(channel.id)).get_connections()}

        self.assertEqual('hello', (await queues[recipient.id].pop()).payload)
        with self.assertRaises(NoMessagesException):
            await queues[other.id].pop()

    async def test_channels_whose_ids_share_a_prefix_do_not_mix(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        a = self._create_channel(sut, channel_id='a')
        a_connection = a.add_connection()
        ab = self._create_channel(sut, channel_id='ab')
        ab_connection = ab.add_connection()
        await sut.persist(a)
        await sut.persist(ab)

        self.assertEqual([a_connection.id], [connection.id for connection in (await sut.load_one('a')).get_connections()])

        await sut.delete('a')

        self.assertEqual([ab_connection.id], [connection.id for connection in (await sut.load_one('ab')).get_connections()])

    async def test_channel_ids_containing_the_key_separator_do_not_mix(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        parent = self._create_channel(sut, channel_id='a')
        parent_connection = parent.add_connection()
        child = self._create_channel(sut, channel_id='a:b')
        child_connection = child.add_connection()
        await sut.persist(parent)
        await sut.persist(child)

        self.assertEqual([parent_connection.id], [c.id for c in (await sut.load_one('a')).get_connections()])

        await sut.delete('a')

        self.assertEqual([child_connection.id], [c.id for c in (await sut.load_one('a:b')).get_connections()])

    async def test_connections_deleted_while_loading_their_channel_are_skipped(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        # E.g. by another process sharing the storage, after the ids of the channel's connections have been read
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        without_queue, without_listener, kept = [channel.add_connection() for _ in range(3)]
        await sut.persist(channel)
        await sut.connections_repository.queues_repository.delete(without_queue.id)
        await sut.connections_repository.listeners_repository.delete(without_listener.id)

        self.assertEqual([kept.id], [connection.id for connection in (await sut.load_one(channel.id)).get_connections()])

    async def test_a_channel_with_incomplete_connections_can_be_deleted(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        # E.g. after an interrupted persist or delete: a missing key must not stop the deletion of the others
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        without_queue, without_listener, complete = [channel.add_connection() for _ in range(3)]
        await sut.persist(channel)
        listeners, queues = sut.connections_repository.listeners_repository, sut.connections_repository.queues_repository
        await queues.delete(without_queue.id)
        await listeners.delete(without_listener.id)

        await sut.delete(channel.id)

        self.assertEqual([], await sut.connections_repository.load_ids(channel.id))
        for repository in (listeners, queues):
            self.assertEqual({}, await repository.load_many([without_queue.id, without_listener.id, complete.id]))

    async def test_ids_of_persisted_channels_are_returned(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channels = [self._create_channel(sut) for _ in range(2)]
        for channel in channels:
            channel.add_connection()
            await sut.persist(channel)

        self.assertCountEqual([channel.id for channel in channels], await sut.load_ids())

    async def test_a_channel_deleted_while_it_is_being_persisted_leaves_nothing_behind(self: 'ChannelRepositoryContract | IsolatedAsyncioTestCase'):
        sut = self.create_builder().build()
        channel = self._create_channel(sut)
        connections = [channel.add_connection() for _ in range(3)]
        await sut.persist(channel)

        await asyncio.gather(sut.persist(channel), sut.delete(channel.id))

        self.assertEqual([], await sut.load_ids())
        self.assertEqual([], await sut.connections_repository.load_ids(channel.id))
        for repository in (sut.connections_repository.listeners_repository, sut.connections_repository.queues_repository):
            self.assertEqual({}, await repository.load_many([connection.id for connection in connections]))
