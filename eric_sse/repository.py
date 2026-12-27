from typing import Iterable, Generic, TypeVar, Callable
from abc import ABC, abstractmethod
from urllib.parse import quote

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


class KvStorage(ABC, Generic[T]):
    """
    Represents a Key Value storage engine. Provides functionalities do load, persist and find by key prefix

    Values are Python objects: implementations choose how to serialise them. With ``pickle``, whoever can write to the
    storage can run code in the application.
    """

    @abstractmethod
    def fetch_by_prefix(self, prefix: str) -> Iterable[T]:
        """
        Search by KV prefix. An empty prefix returns all items.

        Implementations must tolerate deletions of fetched keys while the result is being iterated.
        """
        pass

    @abstractmethod
    def upsert(self, key: str, value: T):
        """Updates or inserts a value given its corresponding key"""
        pass

    @abstractmethod
    def fetch_one(self, key: str) -> T:
        """Return value correspondant to key"""
        pass

    def fetch_many(self, keys: Iterable[str]) -> dict[str, T]:
        """
        Values of the given keys, by key. Missing keys are left out.

        The default implementation calls :meth:`fetch_one` for each key. Override it if the backend can read many keys in
        one call: loading a channel reads all its listeners and queues through it.
        """
        return load_each(self.fetch_one, keys)

    @abstractmethod
    def delete(self, key: str):
        """Idempotent deletion. Do not throw an error on invalid key"""
        pass


class InMemoryStorage(KvStorage[T]):
    """In memory implementation"""
    def __init__(self, items: dict[str, T] | None = None):
        self.items = items or {}

    def fetch_by_prefix(self, prefix: str) -> Iterable[T]:
        for k, obj in list(self.items.items()):
            if k.startswith(prefix):
                yield obj

    def upsert(self, key: str, value: T):
        self.items[key] = value

    def fetch_one(self, key: str) -> T:
        try:
            return self.items[key]
        except KeyError:
            raise ItemNotFound(key=key) from None

    def delete(self, key: str):
        if key not in self.items:
            return
        del self.items[key]

class PrefixedStorage(KvStorage[T]):
    """
    A namespaced view of another :class:`~eric_sse.repository.KvStorage`. All keys are prefixed with **prefix**.

    Allows several repositories to share a single storage instance.
    Prefixes of storages sharing the same instance must not be prefixes of each other.
    """
    def __init__(self, storage: KvStorage, prefix: str):
        self.__storage = storage
        self.__prefix = prefix

    def fetch_by_prefix(self, prefix: str) -> Iterable[T]:
        return self.__storage.fetch_by_prefix(f'{self.__prefix}{prefix}')

    def upsert(self, key: str, value: T):
        self.__storage.upsert(f'{self.__prefix}{key}', value)

    def fetch_one(self, key: str) -> T:
        return self.__storage.fetch_one(f'{self.__prefix}{key}')

    def fetch_many(self, keys: Iterable[str]) -> dict[str, T]:
        if type(self).fetch_one is not PrefixedStorage.fetch_one:
            return super().fetch_many(keys)  # A subclass changes how values are read
        found = self.__storage.fetch_many([f'{self.__prefix}{key}' for key in keys])
        return {key.removeprefix(self.__prefix): value for key, value in found.items()}

    def delete(self, key: str):
        self.__storage.delete(f'{self.__prefix}{key}')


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

    def load(self, connection_id: str) -> L:
        return self.__storage.fetch_one(connection_id)

    def load_many(self, connection_ids: Iterable[str]) -> dict[str, L]:
        if type(self).load is not KvListenerRepository.load:
            return super().load_many(connection_ids)  # A subclass changes how they are loaded
        return self.__storage.fetch_many(connection_ids)

    def persist(self, connection_id: str, listener: L):
        self.__storage.upsert(connection_id, listener)

    def delete(self, connection_id: str):
        self.__storage.delete(connection_id)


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

    def load(self, connection_id: str) -> Q:
        return self.__storage.fetch_one(connection_id)

    def load_many(self, connection_ids: Iterable[str]) -> dict[str, Q]:
        if type(self).load is not KvQueueRepository.load:
            return super().load_many(connection_ids)  # A subclass changes how they are loaded
        return self.__storage.fetch_many(connection_ids)

    def persist(self, connection_id: str, queue: Q):
        self.__storage.upsert(connection_id, queue)

    def delete(self, connection_id: str):
        self.__storage.delete(connection_id)


class ChannelRepository(ChannelRepositoryInterface[C]):
    """
    Persists channels of a given class, using their :meth:`~eric_sse.entities.AbstractChannel.to_dict` and
    :meth:`~eric_sse.entities.AbstractChannel.from_dict` methods.

    Channels it builds get :attr:`connections_repository` as **connections_factory**,
    so that new connections are created by the persistence layer.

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

    def _setup_channel(self, channel: C) -> C:
        stored: AbstractChannel = channel  # see persist
        for connection in self.__connections_repository.load_all(channel_id=stored.id):
            stored.register_connection(connection)
        return channel

    def load_all(self) -> Iterable[C]:
        for channel_data in self.__storage.fetch_by_prefix(''):
            yield self._setup_channel(self.create(channel_data))

    def load_ids(self) -> Iterable[str]:
        """Ids of all channels, without loading their connections."""
        for channel_data in self.__storage.fetch_by_prefix(''):
            yield self.create(channel_data).id

    def load_one(self, channel_id: str) -> C:
        return self._setup_channel(self.create(self.__storage.fetch_one(channel_id)))

    def persist(self, channel: C):
        """Persists channel configuration and its connections. Raises a TypeError if channel is not exactly of **channel_class**."""
        stored: AbstractChannel = channel  # PyCharm infers properties of TypeVar-typed values as property objects
        if type(stored) is not self.__channel_class:
            raise TypeError(f'{type(stored).__name__} channels cannot be persisted by a {self.__channel_class.__name__} repository')
        self.__storage.upsert(stored.id, stored.to_dict())

        persisted_connections_ids = set(self.__connections_repository.load_ids(channel_id=stored.id))
        current_connections_ids = set()

        for connection in stored.get_connections():
            current_connections_ids.add(connection.id)
            self.__connections_repository.persist(channel_id=stored.id, connection=connection)

        for connection_id_to_remove in persisted_connections_ids - current_connections_ids:
            self.__connections_repository.delete(channel_id=stored.id, connection_id=connection_id_to_remove)

    def delete(self, channel_id: str):
        """Deletes channel configuration and its connections. Idempotent."""
        for connection_id in self.__connections_repository.load_ids(channel_id=channel_id):
            self.__connections_repository.delete(channel_id=channel_id, connection_id=connection_id)
        self.__storage.delete(channel_id)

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

    def _load_connection(self, connection_id: str) -> Connection:
        listener = self.__listeners_repository.load(connection_id=connection_id)
        queue = self.__queues_repository.load(connection_id=connection_id)

        return Connection(listener=listener, queue=queue, connection_id=connection_id)

    def load_ids(self, channel_id: str) -> Iterable[str]:
        for connection_data in self.__storage.fetch_by_prefix(self._channel_prefix(channel_id)):
            yield connection_data['id']

    def load_all(self, channel_id: str) -> Iterable[Connection]:
        connection_ids = list(self.load_ids(channel_id))
        listeners = self.__listeners_repository.load_many(connection_ids)
        queues = self.__queues_repository.load_many(connection_ids)
        for connection_id in connection_ids:
            if connection_id in listeners and connection_id in queues:
                yield Connection(listeners[connection_id], queues[connection_id], connection_id)
            else:
                # Deleted by another process since its id was read, or its data is damaged
                logger.warning(f'Connection {connection_id} skipped: its listener or queue is not stored')

    def load_one(self, channel_id: str, connection_id: str) -> Connection:
        return self._load_connection(self.__storage.fetch_one(f'{self._channel_prefix(channel_id)}{connection_id}')['id'])

    def persist(self, channel_id: str, connection: Connection):
        self.__listeners_repository.persist(connection_id=connection.id, listener=connection.listener)
        self.__queues_repository.persist(connection_id=connection.id, queue=connection.queue)
        self.__storage.upsert(f'{self._channel_prefix(channel_id)}{connection.id}', {'id': connection.id})

    def delete(self, channel_id: str, connection_id: str):
        self.__listeners_repository.delete(connection_id=connection_id)
        self.__queues_repository.delete(connection_id=connection_id)
        self.__storage.delete(key=f'{self._channel_prefix(channel_id)}{connection_id}')

