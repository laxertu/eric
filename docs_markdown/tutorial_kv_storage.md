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

A queue only has to implement [`push()`](reference/entities.md#eric_sse.queues.Queue.push) and [`pop()`](reference/entities.md#eric_sse.queues.Queue.pop), and both are
async. `sqlite3` blocks while it works, so here every query runs in a thread. When a client leaves, its pop is cancelled
but the thread goes on: [`finish()`](reference/cancellation.md#eric_sse.cancellation.finish) waits for it, and a message it has already taken goes back to
its place. With an async client you wouldn’t need threads, but you would have to check what it does when a call is
cancelled. [Writing a queue or a storage](docs.md#writing-a-backend) explains the rules.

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
from typing import Any, Awaitable, Callable

from eric_sse import generate_uuid
from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.cancellation import finish
from eric_sse.exception import ItemNotFound, NoMessagesException
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import SSEChannel
from eric_sse.queues import Queue
from eric_sse.repository import KvStorage


def connect(db_path: str) -> sqlite3.Connection:
    # One connection per operation: simple, and safe as operations run in worker threads
    return sqlite3.connect(db_path, isolation_level=None)


async def in_thread(function: Callable, *args, undo: Callable[[Any], Awaitable[None]] | None = None) -> Any:
    """
    Runs a function that blocks without blocking the event loop. Cancelling a task, e.g. because a client left, doesn't
    stop its threads: finish() waits for them, so that nothing changes in the database after the task has ended.
    """
    return await finish(lambda: asyncio.get_running_loop().run_in_executor(None, function, *args), undo=undo)


class SqliteStorage(KvStorage):
    """
    Values are pickled, so any picklable object can be stored.

    sqlite3 blocks while it works, and storage methods run on the event loop: every query runs in a thread. With an async
    client there would be nothing to wrap.

    Loading a pickle can run any code: use it only if nobody else can write to the database.
    """

    def __init__(self, db_path: str):
        self.__db_path = db_path
        with closing(connect(db_path)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value BLOB)')

    async def __query(self, sql: str, params: tuple = ()) -> list[tuple]:
        def run() -> list[tuple]:
            with closing(connect(self.__db_path)) as db:
                return db.execute(sql, params).fetchall()

        return await in_thread(run)

    async def fetch_by_prefix(self, prefix: str) -> list[Any]:
        rows = await self.__query('SELECT value FROM kv WHERE substr(key, 1, ?) = ?', (len(prefix), prefix))
        return [pickle.loads(value) for (value,) in rows]

    async def upsert(self, key: str, value: Any):
        await self.__query('INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)', (key, pickle.dumps(value)))

    async def fetch_one(self, key: str) -> Any:
        rows = await self.__query('SELECT value FROM kv WHERE key = ?', (key,))
        if not rows:
            raise ItemNotFound(key=key)
        return pickle.loads(rows[0][0])

    async def delete(self, key: str):
        await self.__query('DELETE FROM kv WHERE key = ?', (key,))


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

    async def push(self, message: MessageContract) -> None:
        await in_thread(self._insert, None, pickle.dumps(message))

    async def pop(self, timeout: float = 0) -> MessageContract:
        deadline = time.monotonic() + timeout
        while True:
            # If the pop is cancelled nobody will receive the message, so it goes back to its place
            row = await in_thread(self._take, undo=self._put_back)
            if row is not None:
                return pickle.loads(row[1])
            if time.monotonic() >= deadline:
                raise NoMessagesException
            await asyncio.sleep(0.05)

    async def _put_back(self, row: tuple[int, bytes] | None) -> None:
        if row is not None:
            await in_thread(self._insert, *row)

    def _insert(self, message_id: int | None, message: bytes) -> None:
        with closing(connect(self.db_path)) as db:
            # OR IGNORE: finish() may put back a message twice
            db.execute(
                'INSERT OR IGNORE INTO messages (id, queue_id, message) VALUES (?, ?, ?)', (message_id, self.queue_id, message)
            )

    def _take(self) -> tuple[int, bytes] | None:
        with closing(connect(self.db_path)) as db:
            db.execute('BEGIN IMMEDIATE')  # Locks the database, so two consumers can't pop the same message
            row = db.execute(
                'SELECT id, message FROM messages WHERE queue_id = ? ORDER BY id LIMIT 1', (self.queue_id,)
            ).fetchone()
            if row is not None:
                db.execute('DELETE FROM messages WHERE id = ?', (row[0],))
            db.execute('COMMIT')
        return row


def build_repository(db_path: str):
    # One storage for everything: the builder gives channels, connections, listeners and queues their own key prefix.
    # The default queues repository stores queues as they are; queue_factory decides which queues channels create.
    return (
        ChannelRepositoryBuilder(SSEChannel, SqliteStorage(db_path))
        .queues(queue_factory=lambda: SqliteQueue(db_path))
        .build()
    )


async def first_run(db_path: str) -> tuple[str, str]:
    """Creates and persists a channel with one connection, then dispatches messages."""
    repository = build_repository(db_path)

    # Nothing is persisted implicitly: create() only builds the channel, persist() stores it with its connections
    channel = repository.create({'retry_timeout_milliseconds': 1000})
    connection = channel.add_connection()
    await repository.persist(channel)

    # No persist needed: SqliteQueue writes messages itself
    await channel.dispatch(connection.id, Message(msg_type='greeting', msg_payload='hello'))
    await channel.dispatch(connection.id, Message(msg_type='greeting', msg_payload='are you still there?'))
    print(f'First run: persisted channel {channel.id} and dispatched 2 messages')
    return channel.id, connection.id


async def second_run(db_path: str, channel_id: str, connection_id: str):
    """A new process would start here: everything is loaded from the database."""
    repository = build_repository(db_path)
    channel = await repository.load_one(channel_id)
    listener = channel.get_connection(connection_id).listener
    print(f'Second run: loaded channel with retry timeout {channel.retry_timeout_milliseconds} ms')

    received = 0
    async for event in channel.message_stream(connection_id):
        print(f'  {event["event"]}: {event["data"]}')
        received += 1
        if received == 2:
            listener.stop()

    # Removes the channel, its connections, listeners and queues identity
    await repository.delete(channel_id)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = str(Path(tmp) / 'eric.db')
        channel_id, connection_id = asyncio.run(first_run(db_path))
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
