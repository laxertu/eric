import asyncio
from typing import AsyncIterator, Iterable, Generic, Mapping, TypeVar, Callable
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager
from urllib.parse import quote
from weakref import WeakValueDictionary

from eric_sse import get_logger
from eric_sse.connection import Connection, L, Q
from eric_sse.entities import AbstractChannel
from eric_sse.exception import ItemNotFound
from eric_sse.handlers import QueuingErrorHandler, ListenerErrorHandler
from eric_sse.listener import MessageQueueListener
from eric_sse.queues import InMemoryQueue
from eric_sse.interfaces import C, ChannelRepositoryInterface, ConnectionRepositoryInterface, \
    ListenerRepositoryInterface, QueueRepositoryInterface, load_each

logger = get_logger()

T = TypeVar('T')


class _KeyedLocks:
    """
    An asyncio lock per key, kept only while somebody holds it or waits for it, so locks of forgotten keys don't pile up.
    Each event loop has its own ones, as asyncio doesn't allow sharing them. A loop is referenced only while one of its
    locks is in use.
    """
    def __init__(self):
        self.__locks: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = WeakValueDictionary()

    def of(self, key: str) -> asyncio.Lock:
        """Use it at once, as in ``async with locks.of(key)``: another call may return a different lock if this one is dropped."""
        loop_key = (asyncio.get_running_loop(), key)
        lock = self.__locks.get(loop_key)
        if lock is None:
            lock = self.__locks[loop_key] = asyncio.Lock()
        return lock

    async def wait_free(self, key: str) -> None:
        """Waits until nobody holds the lock of **key**, without taking it. Cheap if nobody does."""
        if not self.__locks:  # The usual case, and every pop of a ReliableQueue goes through here
            return
        lock = self.__locks.get((asyncio.get_running_loop(), key))
        if lock is not None:
            async with lock:
                pass


class KvStorage(ABC, Generic[T]):
    """
    Represents a Key Value storage engine. Provides functionalities do load, persist and find by key prefix

    Values are Python objects: implementations choose how to serialise them. With ``pickle``, whoever can write to the
    storage can run code in the application.

    Methods run on the event loop, and must not block it: use an async client, or run a blocking one in a thread.

    A cancelled call, e.g. because a client left, may have been done or not, but **it must not change anything after it has
    ended**. Otherwise a late write could undo a newer one, e.g. bring back a deleted channel. Neither an async client nor
    ``asyncio.to_thread`` is enough by itself: the request may have already been sent, and the server apply it later, and
    threads go on after a cancellation. Check what the client does when it is cancelled, or wait for the call to end with
    :func:`~eric_sse.cancellation.finish`::

        async def delete(self, key: str):
            await finish(lambda: asyncio.get_running_loop().run_in_executor(None, self.client.delete, key))

    See ``SqliteStorage`` in ``examples/tutorial_kv_storage.py``.
    """

    @abstractmethod
    async def fetch_by_prefix(self, prefix: str) -> list[T]:
        """
        Search by KV prefix. An empty prefix returns all items.
        """
        pass

    @abstractmethod
    async def upsert(self, key: str, value: T):
        """Updates or inserts a value given its corresponding key"""
        pass

    async def upsert_many(self, items: Mapping[str, T]):
        """
        Updates or inserts values, given by key. Without items it does nothing.

        It doesn't need to be atomic: if it fails or is cancelled, some values may have been written.

        The default implementation calls :meth:`upsert` for each item. Override it if the backend can write many values in
        one call: persisting a channel writes all its connections, listeners and queues through it.
        """
        for key, value in items.items():
            await self.upsert(key, value)

    @abstractmethod
    async def fetch_one(self, key: str) -> T:
        """Return value correspondant to key"""
        pass

    async def fetch_many(self, keys: Iterable[str]) -> dict[str, T]:
        """
        Values of the given keys, by key. Missing keys are left out.

        The default implementation calls :meth:`fetch_one` for each key. Override it if the backend can read many keys in
        one call: loading a channel reads all its listeners and queues through it.
        """
        return await load_each(self.fetch_one, keys)

    @abstractmethod
    async def delete(self, key: str):
        """Idempotent deletion. Do not throw an error on invalid key"""
        pass

    async def delete_many(self, keys: Iterable[str]):
        """
        Deletes the given keys, ignoring missing ones. Without keys it does nothing.

        It doesn't need to be atomic: if it fails or is cancelled, some keys may have been deleted.

        The default implementation calls :meth:`delete` for each key. Override it if the backend can delete many keys in
        one call: deleting a channel deletes all its connections, listeners and queues through it.
        """
        for key in keys:
            await self.delete(key)


class InMemoryStorage(KvStorage[T]):
    """In memory implementation"""
    def __init__(self, items: dict[str, T] | None = None):
        self.items = items or {}

    async def fetch_by_prefix(self, prefix: str) -> list[T]:
        return [obj for key, obj in self.items.items() if key.startswith(prefix)]

    async def upsert(self, key: str, value: T):
        self.items[key] = value

    async def upsert_many(self, items: Mapping[str, T]):
        if type(self).upsert is not InMemoryStorage.upsert:
            return await super().upsert_many(items)  # A subclass changes how values are written
        self.items.update(items)

    async def fetch_one(self, key: str) -> T:
        try:
            return self.items[key]
        except KeyError:
            raise ItemNotFound(key=key) from None

    async def delete(self, key: str):
        if key not in self.items:
            return
        del self.items[key]

    async def delete_many(self, keys: Iterable[str]):
        if type(self).delete is not InMemoryStorage.delete:
            return await super().delete_many(keys)  # A subclass changes how values are deleted
        for key in keys:
            self.items.pop(key, None)


class PrefixedStorage(KvStorage[T]):
    """
    A namespaced view of another :class:`~eric_sse.repository.KvStorage`. All keys are prefixed with **prefix**.

    Allows several repositories to share a single storage instance.
    Prefixes of storages sharing the same instance must not be prefixes of each other.
    """
    def __init__(self, storage: KvStorage, prefix: str):
        self.__storage = storage
        self.__prefix = prefix

    async def fetch_by_prefix(self, prefix: str) -> list[T]:
        return await self.__storage.fetch_by_prefix(f'{self.__prefix}{prefix}')

    async def upsert(self, key: str, value: T):
        await self.__storage.upsert(f'{self.__prefix}{key}', value)

    async def upsert_many(self, items: Mapping[str, T]):
        if type(self).upsert is not PrefixedStorage.upsert:
            return await super().upsert_many(items)  # A subclass changes how values are written
        await self.__storage.upsert_many({f'{self.__prefix}{key}': value for key, value in items.items()})

    async def fetch_one(self, key: str) -> T:
        return await self.__storage.fetch_one(f'{self.__prefix}{key}')

    async def fetch_many(self, keys: Iterable[str]) -> dict[str, T]:
        if type(self).fetch_one is not PrefixedStorage.fetch_one:
            return await super().fetch_many(keys)  # A subclass changes how values are read
        found = await self.__storage.fetch_many([f'{self.__prefix}{key}' for key in keys])
        return {key.removeprefix(self.__prefix): value for key, value in found.items()}

    async def delete(self, key: str):
        await self.__storage.delete(f'{self.__prefix}{key}')

    async def delete_many(self, keys: Iterable[str]):
        if type(self).delete is not PrefixedStorage.delete:
            return await super().delete_many(keys)  # A subclass changes how values are deleted
        await self.__storage.delete_many([f'{self.__prefix}{key}' for key in keys])


class KvListenerRepository(ListenerRepositoryInterface[L]):
    """
    Listener repository backed by a :class:`~eric_sse.repository.KvStorage`.

    Listeners are stored as they are, keyed by connection id; serialization, if needed, is up to the storage.

    :param storage:
    :param listener_factory: Called by :meth:`create` to create a listener, e.g. a listener class.
        Defaults to :class:`~eric_sse.listener.MessageQueueListener`.
    """
    def __init__(self, storage: KvStorage[L], listener_factory: Callable[[], L] = MessageQueueListener):
        self.__storage = storage
        self.__listener_factory = listener_factory

    def create(self) -> L:
        return self.__listener_factory()

    async def load(self, connection_id: str) -> L:
        return await self.__storage.fetch_one(connection_id)

    async def load_many(self, connection_ids: Iterable[str]) -> dict[str, L]:
        if type(self).load is not KvListenerRepository.load:
            return await super().load_many(connection_ids)  # A subclass changes how they are loaded
        return await self.__storage.fetch_many(connection_ids)

    async def persist(self, connection_id: str, listener: L):
        await self.__storage.upsert(connection_id, listener)

    async def persist_many(self, listeners: Mapping[str, L]):
        if type(self).persist is not KvListenerRepository.persist:
            return await super().persist_many(listeners)  # A subclass changes how they are persisted
        await self.__storage.upsert_many(listeners)

    async def delete(self, connection_id: str):
        await self.__storage.delete(connection_id)

    async def delete_many(self, connection_ids: Iterable[str]):
        if type(self).delete is not KvListenerRepository.delete:
            return await super().delete_many(connection_ids)  # A subclass changes how they are deleted
        await self.__storage.delete_many(connection_ids)


class KvQueueRepository(QueueRepositoryInterface[Q]):
    """
    Queue repository backed by a :class:`~eric_sse.repository.KvStorage`.

    Queues are stored as they are, keyed by connection id; serialization, if needed, is up to the storage.

    Each queue class decides what of its state is serialised. A durable queue keeps its messages in its own
    backend and serialises only its identity and configuration (e.g. through ``__getstate__``), because
    messages are written by the queue itself on every push and pop.
    :class:`~eric_sse.queues.InMemoryQueue` can't be serialised: use it with a storage that keeps objects in process,
    such as :class:`~eric_sse.repository.InMemoryStorage`.

    :param storage:
    :param queue_factory: Called by :meth:`create` to create a queue. Defaults to :class:`~eric_sse.queues.InMemoryQueue`.
    """
    def __init__(self, storage: KvStorage[Q], queue_factory: Callable[[], Q] = InMemoryQueue):
        self.__storage = storage
        self.__queue_factory = queue_factory

    def create(self) -> Q:
        return self.__queue_factory()

    async def load(self, connection_id: str) -> Q:
        return await self.__storage.fetch_one(connection_id)

    async def load_many(self, connection_ids: Iterable[str]) -> dict[str, Q]:
        if type(self).load is not KvQueueRepository.load:
            return await super().load_many(connection_ids)  # A subclass changes how they are loaded
        return await self.__storage.fetch_many(connection_ids)

    async def persist(self, connection_id: str, queue: Q):
        await self.__storage.upsert(connection_id, queue)

    async def persist_many(self, queues: Mapping[str, Q]):
        if type(self).persist is not KvQueueRepository.persist:
            return await super().persist_many(queues)  # A subclass changes how they are persisted
        await self.__storage.upsert_many(queues)

    async def delete(self, connection_id: str):
        await self.__storage.delete(connection_id)

    async def delete_many(self, connection_ids: Iterable[str]):
        if type(self).delete is not KvQueueRepository.delete:
            return await super().delete_many(connection_ids)  # A subclass changes how they are deleted
        await self.__storage.delete_many(connection_ids)


class ChannelRepository(ChannelRepositoryInterface[C]):
    """
    Persists channels of a given class, using their :meth:`~eric_sse.entities.AbstractChannel.to_dict` and
    :meth:`~eric_sse.entities.AbstractChannel.from_dict` methods.

    Channels it builds get :attr:`connections_repository` as **connections_factory**,
    so that new connections are created by the persistence layer.

    Operations on the same channel run one at a time, in the order they are called, e.g. a channel deleted while it is
    being persisted leaves nothing in the storage. Those on different channels don't wait for each other. This doesn't
    cover other processes, other repository objects, even on the same storage, and direct use of
    :attr:`connections_repository`.

    If an operation fails or is cancelled, part of it may have been done: repeat it, or delete the channel. Meanwhile the
    channel is loaded without the connections that are not completely stored. There is an exception: if a connection that
    replaced another one with the same id was being persisted, it may be loaded with its new listener and the old queue, so
    repeat :meth:`persist` with the channel in memory before loading it.

    :param storage: Storage for channels configuration.
    :param connections_repository:
    :param channel_class: Class of channels this repository creates, loads and persists, e.g. :class:`~eric_sse.prefabs.SSEChannel`.
    :param queuing_error_handlers: Registered on every channel created or loaded, see :meth:`~eric_sse.entities.AbstractChannel.add_queuing_error_handler`.
    :param listener_error_handlers: Registered on every channel created or loaded, see :meth:`~eric_sse.entities.AbstractChannel.add_listener_error_handler`.
    """
    def __init__(
            self,
            storage: KvStorage,
            connections_repository: ConnectionRepositoryInterface,
            channel_class: type[C],
            queuing_error_handlers: Iterable[QueuingErrorHandler] = (),
            listener_error_handlers: Iterable[ListenerErrorHandler] = ()
    ):
        self.__storage = storage
        self.__connections_repository = connections_repository
        self.__channel_class = channel_class
        self.__queuing_error_handlers = list(queuing_error_handlers)
        self.__listener_error_handlers = list(listener_error_handlers)
        self.__locks = _KeyedLocks()  # By channel id
        self.__writes = 0  # Channels persisted or deleted, see load_all

    @property
    def connections_repository(self) -> ConnectionRepositoryInterface:
        return self.__connections_repository

    @property
    def channel_class(self) -> type[C]:
        return self.__channel_class

    def create(self, channel_data: dict) -> C:
        """
        Creates a channel. It is not persisted.

        :param dict channel_data: Constructor parameters of **channel_class**, except **connections_factory**.
        """
        channel = self.__channel_class.from_dict(channel_data, connections_factory=self.__connections_repository)
        for queuing_error_handler in self.__queuing_error_handlers:
            channel.add_queuing_error_handler(queuing_error_handler)
        for listener_error_handler in self.__listener_error_handlers:
            channel.add_listener_error_handler(listener_error_handler)
        return channel

    async def _setup_channel(self, channel: C) -> C:
        stored: AbstractChannel = channel  # see persist
        for connection in await self.__connections_repository.load_all(channel_id=stored.id):
            stored.register_connection(connection)
        return channel

    async def load_all(self) -> list[C]:
        """Loads all channels, one at a time. Those deleted meanwhile are left out."""
        writes = self.__writes
        channels = []
        for channel_data in await self.__storage.fetch_by_prefix(''):
            channel = self.create(channel_data)
            async with self.__locks.of(channel.id):
                if self.__writes != writes:  # What has been read may be old
                    try:
                        channel = self.create(await self.__storage.fetch_one(channel.id))
                    except ItemNotFound:
                        continue
                channels.append(await self._setup_channel(channel))
        return channels

    async def load_ids(self) -> list[str]:
        """Ids of all channels, without loading their connections."""
        return [self.create(channel_data).id for channel_data in await self.__storage.fetch_by_prefix('')]

    async def load_one(self, channel_id: str) -> C:
        async with self.__locks.of(channel_id):
            return await self._setup_channel(self.create(await self.__storage.fetch_one(channel_id)))

    @asynccontextmanager
    async def __writing(self, channel_id: str) -> AsyncIterator[None]:
        async with self.__locks.of(channel_id):
            try:
                yield
            finally:
                self.__writes += 1

    async def persist(self, channel: C):
        """
        Persists channel configuration and its connections, as they are when its turn comes: connections added or removed
        meanwhile need another call. Raises a TypeError if channel is not exactly of **channel_class**.
        """
        stored: AbstractChannel = channel  # PyCharm infers properties of TypeVar-typed values as property objects
        if type(stored) is not self.__channel_class:
            raise TypeError(f'{type(stored).__name__} channels cannot be persisted by a {self.__channel_class.__name__} repository')
        async with self.__writing(stored.id):
            connections = list(stored.get_connections())
            await self.__storage.upsert(stored.id, stored.to_dict())

            persisted_connections_ids = await self.__connections_repository.load_ids(channel_id=stored.id)
            await self.__connections_repository.persist_many(channel_id=stored.id, connections=connections)

            removed_ids = set(persisted_connections_ids) - {connection.id for connection in connections}
            await self.__connections_repository.delete_many(channel_id=stored.id, connection_ids=removed_ids)

    async def delete(self, channel_id: str):
        """Deletes channel configuration and its connections. Idempotent."""
        async with self.__writing(channel_id):
            connection_ids = await self.__connections_repository.load_ids(channel_id=channel_id)
            await self.__connections_repository.delete_many(channel_id=channel_id, connection_ids=connection_ids)
            await self.__storage.delete(channel_id)


class ConnectionRepository(ConnectionRepositoryInterface):
    """
    Concrete Connection Repository

    Relies on :class:`~eric_sse.repository.KvStorage` abstraction for final writes of connections data, and on
    correspondant repositories for related objects ones.
    """
    def __init__(
            self,
            storage: KvStorage,
            listeners_repository: ListenerRepositoryInterface,
            queues_repository: QueueRepositoryInterface
    ):
        self.__storage = storage
        self.__listeners_repository = listeners_repository
        self.__queues_repository = queues_repository

    @property
    def queues_repository(self) -> QueueRepositoryInterface:
        return self.__queues_repository

    @property
    def listeners_repository(self) -> ListenerRepositoryInterface:
        return self.__listeners_repository

    def create(self, listener: MessageQueueListener | None = None) -> Connection:
        """Creates a connection. Listener, if not provided, and queue are created by the corresponding repositories."""
        if listener is None:
            listener = self.__listeners_repository.create()
        return Connection(listener=listener, queue=self.__queues_repository.create())

    @staticmethod
    def _channel_prefix(channel_id: str) -> str:
        """Key prefix of a channel's connections. The id is encoded so that it can't contain the separator: otherwise channel ``a`` would match the connections of channel ``a:b``."""
        return f"{quote(channel_id, safe='')}:"

    async def _load_connection(self, connection_id: str) -> Connection:
        listener = await self.__listeners_repository.load(connection_id=connection_id)
        queue = await self.__queues_repository.load(connection_id=connection_id)

        return Connection(listener=listener, queue=queue, connection_id=connection_id)

    async def load_ids(self, channel_id: str) -> list[str]:
        return [data['id'] for data in await self.__storage.fetch_by_prefix(self._channel_prefix(channel_id))]

    async def load_all(self, channel_id: str) -> list[Connection]:
        connection_ids = await self.load_ids(channel_id)
        listeners = await self.__listeners_repository.load_many(connection_ids)
        queues = await self.__queues_repository.load_many(connection_ids)
        connections = []
        for connection_id in connection_ids:
            if connection_id in listeners and connection_id in queues:
                connections.append(Connection(listeners[connection_id], queues[connection_id], connection_id))
            else:
                # Persisting it was interrupted, another process is changing it, or its data is damaged
                logger.warning(f'Connection {connection_id} skipped: its listener or queue is not stored')
        return connections

    async def load_one(self, channel_id: str, connection_id: str) -> Connection:
        data = await self.__storage.fetch_one(f'{self._channel_prefix(channel_id)}{connection_id}')
        return await self._load_connection(data['id'])

    async def persist(self, channel_id: str, connection: Connection):
        # Its id first, and deleted last: if this is interrupted, deleting the channel still finds the listener and queue
        await self.__storage.upsert(f'{self._channel_prefix(channel_id)}{connection.id}', {'id': connection.id})
        await self.__listeners_repository.persist(connection_id=connection.id, listener=connection.listener)
        await self.__queues_repository.persist(connection_id=connection.id, queue=connection.queue)

    async def persist_many(self, channel_id: str, connections: Iterable[Connection]):
        if type(self).persist is not ConnectionRepository.persist:
            return await super().persist_many(channel_id, connections)  # A subclass changes how they are persisted
        connections = list(connections)
        if not connections:
            return
        prefix = self._channel_prefix(channel_id)
        # All the ids first, for the same reason as in persist
        await self.__storage.upsert_many({f'{prefix}{connection.id}': {'id': connection.id} for connection in connections})
        await self.__listeners_repository.persist_many({connection.id: connection.listener for connection in connections})
        await self.__queues_repository.persist_many({connection.id: connection.queue for connection in connections})

    async def delete(self, channel_id: str, connection_id: str):
        await self.__listeners_repository.delete(connection_id=connection_id)
        await self.__queues_repository.delete(connection_id=connection_id)
        await self.__storage.delete(key=f'{self._channel_prefix(channel_id)}{connection_id}')

    async def delete_many(self, channel_id: str, connection_ids: Iterable[str]):
        if type(self).delete is not ConnectionRepository.delete:
            return await super().delete_many(channel_id, connection_ids)  # A subclass changes how they are deleted
        connection_ids = list(connection_ids)
        if not connection_ids:
            return
        prefix = self._channel_prefix(channel_id)
        # All the ids last, for the same reason as in persist
        await self.__listeners_repository.delete_many(connection_ids)
        await self.__queues_repository.delete_many(connection_ids)
        await self.__storage.delete_many([f'{prefix}{connection_id}' for connection_id in connection_ids])

