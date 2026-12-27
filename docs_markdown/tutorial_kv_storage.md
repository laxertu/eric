<a id="persistence-with-a-custom-kvstorage"></a>

# Persistence with a custom KvStorage

The building blocks of [In-memory application](tutorial_in_memory.md), persisted with SQLite from the standard library, so channels,
listeners and pending messages survive an application restart.

The persistence layer needs two pieces from you:

* A [`KvStorage`](reference/persistence.md#eric_sse.repository.KvStorage): a key-value store with prefix search. The library stores everything it
  persists through it. Values are stored as they are, so serialisation (here `pickle`) is up to the storage.
* A durable [`Queue`](reference/entities.md#eric_sse.queues.Queue), if messages must survive a restart. Messages are not saved by the
  storage: a queue writes them itself on every push and pop. When the storage serialises a queue, only its
  identity should be saved. [`InMemoryQueue`](reference/entities.md#eric_sse.queues.InMemoryQueue) can’t be serialised at all, so it only works
  with storages that keep objects in process.

#### WARNING
Loading a pickle can run any code. Whoever can write to the database can run code in your application, so use
`pickle` only if nobody else can write to it: restrict its access, and don’t share it with less trusted
applications. Otherwise serialise with a format that only holds data, such as JSON, converting your objects yourself.

[`ChannelRepositoryBuilder`](reference/persistence.md#eric_sse.builder.ChannelRepositoryBuilder) wires the rest. It gives channels, connections, listeners and
queues their own key prefix in one storage, and returns a channel repository.

Persistence is always explicit: [`create()`](reference/persistence.md#eric_sse.repository.ChannelRepository.create) only builds a channel, and
[`persist()`](reference/persistence.md#eric_sse.repository.ChannelRepository.persist) stores it with its connections.
[`dispatch()`](reference/entities.md#eric_sse.entities.AbstractChannel.dispatch) and [`broadcast()`](reference/entities.md#eric_sse.entities.AbstractChannel.broadcast) never
need a `persist()`.

A queue only has to implement [`pop()`](reference/entities.md#eric_sse.queues.Queue.pop) and [`push()`](reference/entities.md#eric_sse.queues.Queue.push). The inherited
[`wait_pop()`](reference/entities.md#eric_sse.queues.Queue.wait_pop) runs `pop` in a worker thread, so streams never block the event loop.
A message that thread gets after the stream was cancelled is put back at the end of the queue.
Override it if your backend can wait asynchronously.
In the same way, [`push_async()`](reference/entities.md#eric_sse.queues.Queue.push_async) runs `push` in a thread, for
[`dispatch_async()`](reference/entities.md#eric_sse.entities.AbstractChannel.dispatch_async).

```python
"""
Tutorial: persistence with a custom KvStorage.

Channels, listeners and messages survive an application restart, using SQLite from the standard library.
Two classes are needed:

- SqliteStorage: a KvStorage. The library stores everything it persists through it (channels configuration,
  connections, listeners, queues identity), each kind of object under its own key prefix.
- SqliteQueue: a durable Queue. Messages are not persisted by the storage: a queue writes them itself on every
  push and pop, so dispatch and broadcast never require a persist.

Run it with: python examples/tutorial_kv_storage.py
"""
import asyncio
import pickle
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

from eric_sse import generate_uuid
from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.exception import ItemNotFound, NoMessagesException
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import SSEChannel
from eric_sse.queues import Queue
from eric_sse.repository import KvStorage


def connect(db_path: str) -> sqlite3.Connection:
    # One connection per operation: simple, and safe when a queue is used from worker threads (see Queue.wait_pop)
    return sqlite3.connect(db_path, isolation_level=None)


class SqliteStorage(KvStorage):
    """
    Values are pickled, so any picklable object can be stored.

    Loading a pickle can run any code: use it only if nobody else can write to the database.
    """

    def __init__(self, db_path: str):
        self.__db_path = db_path
        with closing(connect(db_path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value BLOB)')

    def __query(self, sql: str, params: tuple = ()) -> list[tuple]:
        with closing(connect(self.__db_path)) as db:
            return db.execute(sql, params).fetchall()

    def fetch_by_prefix(self, prefix: str) -> Iterable[Any]:
        # Results are fetched all at once, so callers can delete keys while iterating (a KvStorage requirement)
        rows = self.__query('SELECT value FROM kv WHERE substr(key, 1, ?) = ?', (len(prefix), prefix))
        return [pickle.loads(value) for (value,) in rows]

    def upsert(self, key: str, value: Any):
        self.__query('INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)', (key, pickle.dumps(value)))

    def fetch_one(self, key: str) -> Any:
        rows = self.__query('SELECT value FROM kv WHERE key = ?', (key,))
        if not rows:
            raise ItemNotFound(key=key)
        return pickle.loads(rows[0][0])

    def delete(self, key: str):
        self.__query('DELETE FROM kv WHERE key = ?', (key,))


class SqliteQueue(Queue):
    """
    A durable queue. When the storage pickles it, only its identity (database path and queue id) is saved:
    its messages stay in the messages table.
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        self.queue_id = generate_uuid()
        with closing(connect(db_path)) as db:
            db.execute(
                'CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, queue_id TEXT, message BLOB)'
            )

    def push(self, message: MessageContract) -> None:
        with closing(connect(self.db_path)) as db:
            db.execute('INSERT INTO messages (queue_id, message) VALUES (?, ?)', (self.queue_id, pickle.dumps(message)))

    def pop(self, timeout: float = 0) -> MessageContract:
        deadline = time.monotonic() + timeout
        while True:
            with closing(connect(self.db_path)) as db:
                db.execute('BEGIN IMMEDIATE')  # Locks the database, so two consumers can't pop the same message
                row = db.execute(
                    'SELECT id, message FROM messages WHERE queue_id = ? ORDER BY id LIMIT 1', (self.queue_id,)
                ).fetchone()
                if row is not None:
                    db.execute('DELETE FROM messages WHERE id = ?', (row[0],))
                db.execute('COMMIT')
            if row is not None:
                return pickle.loads(row[1])
            if time.monotonic() >= deadline:
                raise NoMessagesException
            time.sleep(0.05)
    # wait_pop() is inherited: it runs pop() with a timeout in a worker thread, so the event loop is never blocked.


def build_repository(db_path: str):
    # One storage for everything: the builder gives channels, connections, listeners and queues their own key prefix.
    # The default queues repository stores queues as they are; queue_factory decides which queues channels create.
    return (
        ChannelRepositoryBuilder(SSEChannel, SqliteStorage(db_path))
        .queues(queue_factory=lambda: SqliteQueue(db_path))
        .build()
    )


def first_run(db_path: str) -> tuple[str, str]:
    """Creates and persists a channel with one connection, then dispatches messages."""
    repository = build_repository(db_path)

    # Nothing is persisted implicitly: create() only builds the channel, persist() stores it with its connections
    channel = repository.create({'retry_timeout_milliseconds': 1000})
    connection = channel.add_connection()
    repository.persist(channel)

    # No persist needed: SqliteQueue writes messages itself
    channel.dispatch(connection.id, Message(msg_type='greeting', msg_payload='hello'))
    channel.dispatch(connection.id, Message(msg_type='greeting', msg_payload='are you still there?'))
    print(f'First run: persisted channel {channel.id} and dispatched 2 messages')
    return channel.id, connection.id


async def second_run(db_path: str, channel_id: str, connection_id: str):
    """A new process would start here: everything is loaded from the database."""
    repository = build_repository(db_path)
    channel = repository.load_one(channel_id)
    listener = channel.get_connection(connection_id).listener
    print(f'Second run: loaded channel with retry timeout {channel.retry_timeout_milliseconds} ms')

    received = 0
    async for event in channel.message_stream(connection_id):
        print(f'  {event["event"]}: {event["data"]}')
        received += 1
        if received == 2:
            listener.stop()

    # Removes the channel, its connections, listeners and queues identity
    repository.delete(channel_id)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = str(Path(tmp) / 'eric.db')
        channel_id, connection_id = first_run(db_path)
        asyncio.run(second_run(db_path, channel_id, connection_id))


if __name__ == '__main__':
    main()
```

Output:

```default
First run: persisted channel 0801e78c-2985-44fd-92f3-6d0a0a20a3d3 and dispatched 2 messages
Second run: loaded channel with retry timeout 1000 ms
  greeting: hello
  greeting: are you still there?
```
