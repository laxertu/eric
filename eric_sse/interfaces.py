from abc import ABC, abstractmethod
from typing import Awaitable, Callable, Generic, Iterable, Mapping, TypeVar

from eric_sse.entities import AbstractChannel
from eric_sse.connection import Connection, ConnectionsFactory, L, Q
from eric_sse.exception import ItemNotFound

C = TypeVar('C', bound=AbstractChannel)
_T = TypeVar('_T')


async def load_each(load: Callable[[str], Awaitable[_T]], keys: Iterable[str]) -> dict[str, _T]:
    """What **load** returns for each key, by key, leaving out those that raise an ItemNotFound."""
    found = {}
    for key in keys:
        try:
            found[key] = await load(key)
        except ItemNotFound:
            pass
    return found


class QueueRepositoryInterface(ABC, Generic[Q]):
    """Generic in the class of queues it creates, loads and persists."""

    @abstractmethod
    def create(self) -> Q:
        """Creates a new queue. It is not persisted."""
        pass

    @abstractmethod
    async def load(self, connection_id: str) -> Q:
        """Loads a queue given the connection id it belongs to."""
        pass

    async def load_many(self, connection_ids: Iterable[str]) -> dict[str, Q]:
        """
        Queues of the given connections, by connection id. Missing ones are left out.
        Calls :meth:`load` for each one: override it if they can be loaded together.
        """
        return await load_each(self.load, connection_ids)

    @abstractmethod
    async def persist(self, connection_id: str, queue: Q):
        """Persists queue and assign to connection."""
        pass

    async def persist_many(self, queues: Mapping[str, Q]):
        """
        Persists queues, given by the id of the connection they belong to. If it fails, some may have been persisted.
        Calls :meth:`persist` for each one: override it if they can be written together.
        """
        for connection_id, queue in queues.items():
            await self.persist(connection_id, queue)

    @abstractmethod
    async def delete(self, connection_id: str):
        """Deletes a queue given the connection id it belongs to."""
        pass

    async def delete_many(self, connection_ids: Iterable[str]):
        """
        Deletes the queues of the given connections. If it fails, some may have been deleted.
        Calls :meth:`delete` for each one: override it if they can be deleted together.
        """
        for connection_id in connection_ids:
            await self.delete(connection_id)


class ListenerRepositoryInterface(ABC, Generic[L]):
    """Generic in the class of listeners it creates, loads and persists."""
    @abstractmethod
    def create(self) -> L:
        """Creates a new listener. It is not persisted."""
        pass

    @abstractmethod
    async def load(self, connection_id: str) -> L:
        """Loads a listener given the connection id it belongs to."""
        pass

    async def load_many(self, connection_ids: Iterable[str]) -> dict[str, L]:
        """
        Listeners of the given connections, by connection id. Missing ones are left out.
        Calls :meth:`load` for each one: override it if they can be loaded together.
        """
        return await load_each(self.load, connection_ids)

    @abstractmethod
    async def persist(self, connection_id: str, listener: L):
        """Persists listener and assign to connection."""
        pass

    async def persist_many(self, listeners: Mapping[str, L]):
        """
        Persists listeners, given by the id of the connection they belong to. If it fails, some may have been persisted.
        Calls :meth:`persist` for each one: override it if they can be written together.
        """
        for connection_id, listener in listeners.items():
            await self.persist(connection_id, listener)

    @abstractmethod
    async def delete(self, connection_id: str):
        """Deleted a listener given the connection id it belongs to."""
        pass

    async def delete_many(self, connection_ids: Iterable[str]):
        """
        Deletes the listeners of the given connections. If it fails, some may have been deleted.
        Calls :meth:`delete` for each one: override it if they can be deleted together.
        """
        for connection_id in connection_ids:
            await self.delete(connection_id)


class ConnectionRepositoryInterface(ConnectionsFactory, ABC):
    """
    Persists connections, and creates them using its listeners and queues repositories.

    Channel repositories inject it as **connections_factory** into the channels they build.
    """
    @property
    @abstractmethod
    def queues_repository(self) -> QueueRepositoryInterface:
        pass

    @property
    @abstractmethod
    def listeners_repository(self) -> ListenerRepositoryInterface:
        pass

    @abstractmethod
    async def load_ids(self, channel_id: str) -> list[str]:
        """Ids of the connections managed by a given channel, without loading their listeners and queues."""
        pass

    @abstractmethod
    async def load_all(self, channel_id: str) -> list[Connection]:
        """Loads all connections managed by a given channel"""
        pass

    @abstractmethod
    async def load_one(self, channel_id: str, connection_id: str) -> Connection:
        """Loads a connection given the connection and channel id it belongs to."""
        pass

    @abstractmethod
    async def persist(self, channel_id: str, connection: Connection):
        """Persists a connection and assign it to a channel."""
        pass

    async def persist_many(self, channel_id: str, connections: Iterable[Connection]):
        """
        Persists connections and assigns them to a channel. If it fails or is cancelled, part of it may have been done:
        what is stored must still be found by :meth:`load_ids`, or it could never be deleted.
        Calls :meth:`persist` for each one: override it if they can be written together.
        """
        for connection in connections:
            await self.persist(channel_id, connection)

    @abstractmethod
    async def delete(self, channel_id: str, connection_id: str):
        """Deletes a connection given the connection and channel id it belongs to."""
        pass

    async def delete_many(self, channel_id: str, connection_ids: Iterable[str]):
        """
        Deletes connections of a channel. If it fails or is cancelled, part of it may have been done: :meth:`load_ids`
        must still find the connections that are not completely deleted.
        Calls :meth:`delete` for each one: override it if they can be deleted together.
        """
        for connection_id in connection_ids:
            await self.delete(channel_id, connection_id)


class ChannelRepositoryInterface(ABC, Generic[C]):
    """Generic in the class of channels it handles."""
    @property
    @abstractmethod
    def connections_repository(self) -> ConnectionRepositoryInterface:
        """Repository to be used to persist connections. It is also the connections factory injected into the channels it builds."""
        pass

    @abstractmethod
    async def load_all(self) -> list[C]:
        """Loads all channels"""
        pass

    async def load_ids(self) -> list[str]:
        """Ids of all channels. Loads the channels: override it if ids can be read alone."""
        return [channel.id for channel in await self.load_all()]

    @abstractmethod
    async def load_one(self, channel_id: str) -> C:
        """Loads a channel given its id"""
        pass

    @abstractmethod
    async def persist(self, channel: C):
        """Persists a channel"""
        pass

    @abstractmethod
    async def delete(self, channel_id: str):
        """Deletes a channel given its id"""
        pass

    @abstractmethod
    def create(self, channel_data: dict) -> C:
        """Creates a new channel and configures it depending on channel_data."""
        pass

