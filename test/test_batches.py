"""Storages and queues can work on many items at once: channels and repositories use it when they can."""
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.connection import Connection
from eric_sse.contracts.doubles import RecordingQueuingErrorHandler
from eric_sse.exception import NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel
from eric_sse.queues import InMemoryQueue
from eric_sse.repository import ChannelRepository, ConnectionRepository, InMemoryStorage, KvListenerRepository, \
    KvQueueRepository, PrefixedStorage


class BatchStorage(InMemoryStorage):
    """As a storage whose backend reads and writes many keys in one call: counts the calls, and those without keys."""
    def __init__(self):
        super().__init__()
        self.calls = 0
        self.empty_writes = 0

    async def fetch_one(self, key):
        self.calls += 1
        return await super().fetch_one(key)

    async def fetch_by_prefix(self, prefix):
        self.calls += 1
        return await super().fetch_by_prefix(prefix)

    async def fetch_many(self, keys):
        self.calls += 1
        return {key: self.items[key] for key in keys if key in self.items}

    async def upsert(self, key, value):
        self.calls += 1
        await super().upsert(key, value)

    async def upsert_many(self, items):
        self.calls += 1
        self.empty_writes += not items
        self.items.update(items)

    async def delete(self, key):
        self.calls += 1
        await super().delete(key)

    async def delete_many(self, keys):
        self.calls += 1
        keys = list(keys)
        self.empty_writes += not keys
        for key in keys:
            self.items.pop(key, None)


class BatchQueue(InMemoryQueue):
    """As a queue whose backend pushes to many queues in one call: records the size of each one."""
    batches: list[int] = []

    def __init__(self, fails: bool = False):
        super().__init__()
        self.fails = fails

    @classmethod
    async def push_to_many(cls, pushes):
        cls.batches.append(len(pushes))
        return [RuntimeError('push failed') if queue.fails else await queue.push(message) for queue, message in pushes]


class BackendDownQueue(InMemoryQueue):
    @classmethod
    async def push_to_many(cls, pushes):
        raise RuntimeError('backend down')


def connect(channel, queue) -> Connection:
    connection = Connection(listener=MessageQueueListener(), queue=queue)
    channel.register_connection(connection)
    connection.listener.start()
    return connection


class LoadingAChannel(IsolatedAsyncioTestCase):

    async def test_storage_calls_do_not_grow_with_the_number_of_connections(self):
        calls = []
        for connections in (1, 50):
            storage = BatchStorage()
            repository = ChannelRepositoryBuilder(SSEChannel, storage).build()
            channel = repository.create({})
            for _ in range(connections):
                channel.add_connection()
            await repository.persist(channel)
            storage.calls = 0

            self.assertEqual(connections, len(list((await repository.load_one(channel.id)).get_connections())))
            calls.append(storage.calls)

        self.assertEqual(calls[0], calls[1])

    async def test_reading_the_ids_of_channels_does_not_load_their_connections(self):
        storage = BatchStorage()
        repository = ChannelRepositoryBuilder(SSEChannel, storage).build()
        for _ in range(3):
            channel = repository.create({})
            channel.add_connection()
            await repository.persist(channel)
        storage.calls = 0

        self.assertEqual(3, len(list(await repository.load_ids())))
        self.assertEqual(1, storage.calls)

    async def test_storages_read_many_values_leaving_out_missing_keys(self):
        storage = InMemoryStorage()
        prefixed = PrefixedStorage(storage, 'p:')
        await prefixed.upsert('a', 1)
        await prefixed.upsert('b', 2)

        self.assertEqual({'a': 1, 'b': 2}, await prefixed.fetch_many(['a', 'missing', 'b']))
        self.assertEqual({'p:a': 1}, await storage.fetch_many(['a', 'p:a']))

    async def test_subclasses_that_only_change_how_one_item_is_read_are_respected(self):
        # Written before batches existed, e.g. to decrypt a value or to give a listener its database client
        class Storage(PrefixedStorage):
            async def fetch_one(self, key):
                return (await super().fetch_one(key)) + ' changed'

        class Listeners(KvListenerRepository):
            async def load(self, connection_id):
                return (await super().load(connection_id)) + ' changed'

        class Queues(KvQueueRepository):
            async def load(self, connection_id):
                return (await super().load(connection_id)) + ' changed'

        storage = InMemoryStorage({'p:a': 'value', 'a': 'value'})

        self.assertEqual({'a': 'value changed'}, await Storage(storage, 'p:').fetch_many(['a']))
        self.assertEqual({'a': 'value changed'}, await Listeners(storage).load_many(['a']))
        self.assertEqual({'a': 'value changed'}, await Queues(storage).load_many(['a']))


class WritingAChannel(IsolatedAsyncioTestCase):

    async def calls_to_write(self, connections: int) -> list[int]:
        """Storage calls to persist a channel, persist it unchanged, persist it without its connections, and delete it."""
        storage = BatchStorage()
        repository = ChannelRepositoryBuilder(SSEChannel, storage).build()
        channel, emptied = repository.create({}), repository.create({})
        removed = [emptied.add_connection() for _ in range(connections)]
        for _ in range(connections):
            channel.add_connection()
        await repository.persist(emptied)
        for connection in removed:
            emptied.remove_connection(connection.id)

        calls = []
        for write in (
                lambda: repository.persist(channel),
                lambda: repository.persist(channel),
                lambda: repository.persist(emptied),
                lambda: repository.delete(channel.id),
        ):
            storage.calls = 0
            await write()
            calls.append(storage.calls)

        self.assertEqual([emptied.id], await repository.load_ids())
        self.assertEqual(1, len(storage.items))
        return calls

    async def test_storage_calls_do_not_grow_with_the_number_of_connections(self):
        self.assertEqual(await self.calls_to_write(connections=1), await self.calls_to_write(connections=50))

    async def test_the_storage_is_not_called_to_write_nothing(self):
        storage = BatchStorage()
        repository = ChannelRepositoryBuilder(SSEChannel, storage).build()
        channel = repository.create({})

        await repository.persist(channel)
        await repository.delete(channel.id)

        self.assertEqual(0, storage.empty_writes)

    async def test_storages_write_many_values_and_ignore_missing_keys_when_deleting(self):
        storage = InMemoryStorage({'a': 0})
        prefixed = PrefixedStorage(storage, 'p:')

        await prefixed.upsert_many({'a': 1, 'b': 2, 'c': 3})
        self.assertEqual({'a': 0, 'p:a': 1, 'p:b': 2, 'p:c': 3}, storage.items)

        await prefixed.delete_many(['a', 'missing', 'b'])
        self.assertEqual({'a': 0, 'p:c': 3}, storage.items)

        await prefixed.upsert_many({})
        await prefixed.delete_many([])
        self.assertEqual({'a': 0, 'p:c': 3}, storage.items)

    async def test_subclasses_that_only_change_how_one_item_is_written_are_respected(self):
        # E.g. to encrypt values, or to clean up something else when an item is deleted
        deleted = []

        class InMemory(InMemoryStorage):
            async def upsert(self, key, value):
                await super().upsert(key, f'{value} changed')

            async def delete(self, key):
                deleted.append(key)
                await super().delete(key)

        class Prefixed(PrefixedStorage):
            async def upsert(self, key, value):
                await super().upsert(key, f'{value} changed')

            async def delete(self, key):
                deleted.append(key)
                await super().delete(key)

        for create in (InMemory, lambda: Prefixed(InMemoryStorage(), 'p:')):
            deleted.clear()
            storage = create()

            await storage.upsert_many({'a': 'value'})
            self.assertEqual('value changed', await storage.fetch_one('a'))

            await storage.delete_many(['a'])
            self.assertEqual(['a'], deleted)
            self.assertEqual([], await storage.fetch_by_prefix(''))

    async def test_repositories_that_only_change_how_one_item_is_written_are_respected(self):
        written = []

        def recording(repository_class):
            class Repository(repository_class):
                async def persist(self, *args, **kwargs):
                    written.append(('persist', repository_class))
                    await super().persist(*args, **kwargs)

                async def delete(self, *args, **kwargs):
                    written.append(('delete', repository_class))
                    await super().delete(*args, **kwargs)
            return Repository

        storage = InMemoryStorage()
        connections = recording(ConnectionRepository)(
            PrefixedStorage(storage, 'connection:'),
            recording(KvListenerRepository)(PrefixedStorage(storage, 'listener:')),
            recording(KvQueueRepository)(PrefixedStorage(storage, 'queue:'))
        )
        repository = ChannelRepository(PrefixedStorage(storage, 'channel:'), connections, SSEChannel)
        channel = repository.create({})
        for _ in range(2):
            channel.add_connection()

        await repository.persist(channel)
        await repository.delete(channel.id)

        classes = (ConnectionRepository, KvListenerRepository, KvQueueRepository)
        self.assertCountEqual([(step, c) for step in ('persist', 'delete') for c in classes for _ in range(2)], written)
        self.assertEqual({}, storage.items)


class Broadcasting(IsolatedAsyncioTestCase):

    def setUp(self):
        BatchQueue.batches = []
        self.errors = RecordingQueuingErrorHandler()
        self.channel = SSEChannel()
        self.channel.add_queuing_error_handler(self.errors)

    async def test_queues_of_the_same_class_are_pushed_together(self):
        batched = [connect(self.channel, BatchQueue()) for _ in range(3)]
        other = connect(self.channel, InMemoryQueue())

        await self.channel.broadcast(Message(msg_type='test'))

        self.assertEqual([3], BatchQueue.batches)
        for connection in [*batched, other]:
            self.assertEqual('test', (await self.channel.wait_next(connection.id, 0)).type)

    async def test_the_hook_decides_for_the_connections_that_get_the_message(self):
        """A connection replaced while the message is being pushed: the decision for the new one doesn't apply to the old"""
        class ReplacingQueue(InMemoryQueue):
            """As a slow queue, when meanwhile another connection is replaced"""
            async def push(self, message):
                channel.register_connection(new)
                await super().push(message)

        class RestrictedChannel(SSEChannel):
            def before_dispatch(self, connection_id, msg):
                return msg if self.get_connection(connection_id) in allowed else None

        channel = RestrictedChannel()
        first, old = connect(channel, ReplacingQueue()), connect(channel, InMemoryQueue())
        new = Connection(MessageQueueListener(), InMemoryQueue(), old.id)
        allowed = [first, new]

        await channel.broadcast(Message(msg_type='secret'))

        self.assertEqual('secret', (await first.queue.pop()).type)
        for connection in (old, new):  # The new one was not there when the broadcast started
            with self.assertRaises(NoMessagesException):
                await connection.queue.pop()

    async def test_only_the_queues_that_failed_are_reported(self):
        healthy, broken = connect(self.channel, BatchQueue()), connect(self.channel, BatchQueue(fails=True))

        await self.channel.broadcast(Message(msg_type='test'))

        self.assertEqual('test', (await self.channel.wait_next(healthy.id, 0)).type)
        self.assertEqual([('push', broken.id, 'test', 'push failed')], self.errors.events)

    async def test_a_batch_that_fails_as_a_whole_does_not_stop_the_others(self):
        broken = connect(self.channel, BackendDownQueue())
        healthy = connect(self.channel, InMemoryQueue())

        await self.channel.broadcast(Message(msg_type='test'))

        self.assertEqual('test', (await self.channel.wait_next(healthy.id, 0)).type)
        self.assertEqual([('push', broken.id, 'test', 'backend down')], self.errors.events)

    async def test_messages_changed_or_dropped_by_the_hook_are_respected(self):
        class PersonalChannel(SSEChannel):
            def before_dispatch(self, connection_id, msg):
                return None if connection_id == dropped.id else Message(msg.type, connection_id)

        channel = PersonalChannel()
        dropped, first, second = [connect(channel, BatchQueue()) for _ in range(3)]

        await channel.broadcast(Message(msg_type='test'))

        self.assertEqual([2], BatchQueue.batches)
        self.assertEqual([first.id, second.id], [(await channel.wait_next(c.id, 0)).payload for c in (first, second)])

    async def test_a_hook_that_fails_does_not_lose_the_messages_already_accepted(self):
        class FailingChannel(SSEChannel):
            def before_dispatch(self, connection_id, msg):
                if connection_id == refused.id:
                    raise ValueError('refused')
                return msg

        for queue_class in (BatchQueue, InMemoryQueue):
            with self.subTest(queue_class.__name__):
                channel = FailingChannel()
                accepted, refused = [connect(channel, queue_class()) for _ in range(2)]

                with self.assertRaises(ValueError):
                    await channel.broadcast(Message(msg_type='test'))

                self.assertEqual('test', (await channel.wait_next(accepted.id, 0)).type)
