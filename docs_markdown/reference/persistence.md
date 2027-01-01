<a id="persistence"></a>

# Persistence

<a id="module-eric_sse.builder"></a>

<a id="builder"></a>

## Builder

<a id="eric_sse.builder.ChannelRepositoryBuilder"></a>

### *class* ChannelRepositoryBuilder

Wires a channel repository and its connections, listeners and queues repositories.

Every part is stored in **storage** under its own namespace (`channel:`, `connection:`, `listener:`, `queue:`),
unless a dedicated storage or repository is given for it. Each method returns the builder, so calls can be chained:

```default
repository = (
    ChannelRepositoryBuilder(SSEChannel, storage)
    .listeners(MyListener)
    .queues_repository(MyQueuesRepository(connection))
    .build()
)
```

Channels built by the resulting repository create their listeners and queues through it.
Nothing is persisted implicitly: call the repository’s `persist` when needed.

When a part is configured more than once, the last call wins, except for error handlers, that are added.

The builder is generic in **channel_class**, so type checkers know which channels the repository returns.

* **Parameters:**
  * **channel_class** – Class of channels the repository creates, loads and persists, e.g. [`SSEChannel`](prefabs.md#eric_sse.prefabs.SSEChannel).
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage)) – Default storage. Defaults to a new [`InMemoryStorage`](#eric_sse.repository.InMemoryStorage).

<a id="eric_sse.builder.ChannelRepositoryBuilder.__init__"></a>

#### \_\_init_\_(channel_class, storage=None)

* **Parameters:**
  * **channel_class** ([*type*](https://docs.python.org/3/builtins/functions.html#type) *[**C* *]*)
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage) *|* *None*)

<a id="eric_sse.builder.ChannelRepositoryBuilder.channels"></a>

#### channels(storage)

* **Parameters:**
  **storage** ([*KvStorage*](#eric_sse.repository.KvStorage)) – Dedicated storage for channels.
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.connections"></a>

#### connections(storage)

* **Parameters:**
  **storage** ([*KvStorage*](#eric_sse.repository.KvStorage)) – Dedicated storage for connections.
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.listeners"></a>

#### listeners(listener_factory=<class 'eric_sse.listener.MessageQueueListener'>, storage=None)

Uses a [`KvListenerRepository`](#eric_sse.repository.KvListenerRepository).

* **Parameters:**
  * **listener_factory** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[* *]* *,* [*MessageQueueListener*](entities.md#eric_sse.listener.MessageQueueListener) *]*) – Called once per connection to create its listener: a listener class, or any callable
    returning a listener, e.g. `lambda: ProfiledListener(MyListener())`.
    Defaults to [`MessageQueueListener`](entities.md#eric_sse.listener.MessageQueueListener).
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage) *|* *None*) – Dedicated storage for listeners.
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.listeners_repository"></a>

#### listeners_repository(repository)

Uses a custom listeners repository, that also decides which listeners are created.

* **Parameters:**
  **repository** ([*ListenerRepositoryInterface*](#eric_sse.interfaces.ListenerRepositoryInterface))
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.queues"></a>

#### queues(queue_factory=<class 'eric_sse.queues.InMemoryQueue'>, storage=None)

Uses a [`KvQueueRepository`](#eric_sse.repository.KvQueueRepository).

* **Parameters:**
  * **queue_factory** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[* *]* *,* [*Queue*](entities.md#eric_sse.queues.Queue) *]*) – Called once per connection to create its queue. Defaults to [`InMemoryQueue`](entities.md#eric_sse.queues.InMemoryQueue).
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage) *|* *None*) – Dedicated storage for queues.
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.queues_repository"></a>

#### queues_repository(repository)

Uses a custom queues repository, that also decides which queues are created.

* **Parameters:**
  **repository** ([*QueueRepositoryInterface*](#eric_sse.interfaces.QueueRepositoryInterface))
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.queuing_error_handler"></a>

#### queuing_error_handler(handler)

Adds a handler registered on every channel created or loaded by the repository.
Unlike other parts, repeated calls add handlers instead of replacing them.

* **Parameters:**
  **handler** ([*QueuingErrorHandler*](handlers.md#eric_sse.handlers.QueuingErrorHandler))
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.listener_error_handler"></a>

#### listener_error_handler(handler)

Adds a handler registered on every channel created or loaded by the repository.
Unlike other parts, repeated calls add handlers instead of replacing them.

* **Parameters:**
  **handler** ([*ListenerErrorHandler*](handlers.md#eric_sse.handlers.ListenerErrorHandler))
* **Return type:**
  [*ChannelRepositoryBuilder*](#eric_sse.builder.ChannelRepositoryBuilder)[*C*]

<a id="eric_sse.builder.ChannelRepositoryBuilder.build"></a>

#### build()

Returns a new channel repository. The builder can be reused.

* **Return type:**
  [*ChannelRepository*](#eric_sse.repository.ChannelRepository)[*C*]

<a id="module-eric_sse.repository"></a>

<a id="base-repositories"></a>

## Base repositories

<a id="eric_sse.repository._KeyedLocks"></a>

### *class* \_KeyedLocks

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

An asyncio lock per key, kept only while somebody holds it or waits for it, so locks of forgotten keys don’t pile up.
Each event loop has its own ones, as asyncio doesn’t allow sharing them. A loop is referenced only while one of its
locks is in use.

<a id="eric_sse.repository._KeyedLocks.__init__"></a>

#### \_\_init_\_()

<a id="eric_sse.repository._KeyedLocks.of"></a>

#### of(key)

Use it at once, as in `async with locks.of(key)`: another call may return a different lock if this one is dropped.

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *Lock*

<a id="eric_sse.repository._KeyedLocks.wait_free"></a>

#### *async* wait_free(key)

Waits until nobody holds the lock of **key**, without taking it. Cheap if nobody does.

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  None

<a id="eric_sse.repository.KvStorage"></a>

### *class* KvStorage

Bases: [`ABC`](https://docs.python.org/3/library/abc.html#abc.ABC), [`Generic`](https://docs.python.org/3/library/typing.html#typing.Generic)[`T`]

Represents a Key Value storage engine. Provides functionalities do load, persist and find by key prefix

Values are Python objects: implementations choose how to serialise them. With `pickle`, whoever can write to the
storage can run code in the application.

Methods run on the event loop, and must not block it: use an async client, or run a blocking one in a thread.

A cancelled call, e.g. because a client left, may have been done or not, but **it must not change anything after it has
ended**. Otherwise a late write could undo a newer one, e.g. bring back a deleted channel. Neither an async client nor
`asyncio.to_thread` is enough by itself: the request may have already been sent, and the server apply it later, and
threads go on after a cancellation. Check what the client does when it is cancelled, or wait for the call to end with
[`finish()`](cancellation.md#eric_sse.cancellation.finish):

```default
async def delete(self, key: str):
    await finish(lambda: asyncio.get_running_loop().run_in_executor(None, self.client.delete, key))
```

See `SqliteStorage` in `examples/tutorial_kv_storage.py`.

<a id="eric_sse.repository.KvStorage.fetch_by_prefix"></a>

#### *abstractmethod async* fetch_by_prefix(prefix)

Search by KV prefix. An empty prefix returns all items.

* **Parameters:**
  **prefix** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[*T*]

<a id="eric_sse.repository.KvStorage.upsert"></a>

#### *abstractmethod async* upsert(key, value)

Updates or inserts a value given its corresponding key

* **Parameters:**
  * **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **value** (*T*)

<a id="eric_sse.repository.KvStorage.upsert_many"></a>

#### *async* upsert_many(items)

Updates or inserts values, given by key. Without items it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some values may have been written.

The default implementation calls [`upsert()`](#eric_sse.repository.KvStorage.upsert) for each item. Override it if the backend can write many values in
one call: persisting a channel writes all its connections, listeners and queues through it.

* **Parameters:**
  **items** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *T* *]*)

<a id="eric_sse.repository.KvStorage.fetch_one"></a>

#### *abstractmethod async* fetch_one(key)

Return value correspondant to key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *T*

<a id="eric_sse.repository.KvStorage.fetch_many"></a>

#### *async* fetch_many(keys)

Values of the given keys, by key. Missing keys are left out.

The default implementation calls [`fetch_one()`](#eric_sse.repository.KvStorage.fetch_one) for each key. Override it if the backend can read many keys in
one call: loading a channel reads all its listeners and queues through it.

* **Parameters:**
  **keys** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *T*]

<a id="eric_sse.repository.KvStorage.delete"></a>

#### *abstractmethod async* delete(key)

Idempotent deletion. Do not throw an error on invalid key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.KvStorage.delete_many"></a>

#### *async* delete_many(keys)

Deletes the given keys, ignoring missing ones. Without keys it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some keys may have been deleted.

The default implementation calls [`delete()`](#eric_sse.repository.KvStorage.delete) for each key. Override it if the backend can delete many keys in
one call: deleting a channel deletes all its connections, listeners and queues through it.

* **Parameters:**
  **keys** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.repository.InMemoryStorage"></a>

### *class* InMemoryStorage

Bases: [`KvStorage`](#eric_sse.repository.KvStorage)[`T`]

In memory implementation

<a id="eric_sse.repository.InMemoryStorage.__init__"></a>

#### \_\_init_\_(items=None)

* **Parameters:**
  **items** ([*dict*](https://docs.python.org/3/builtins/stdtypes.html#dict) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *T* *]*  *|* *None*)

<a id="eric_sse.repository.InMemoryStorage.fetch_by_prefix"></a>

#### *async* fetch_by_prefix(prefix)

Search by KV prefix. An empty prefix returns all items.

* **Parameters:**
  **prefix** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[*T*]

<a id="eric_sse.repository.InMemoryStorage.upsert"></a>

#### *async* upsert(key, value)

Updates or inserts a value given its corresponding key

* **Parameters:**
  * **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **value** (*T*)

<a id="eric_sse.repository.InMemoryStorage.upsert_many"></a>

#### *async* upsert_many(items)

Updates or inserts values, given by key. Without items it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some values may have been written.

The default implementation calls [`upsert()`](#eric_sse.repository.InMemoryStorage.upsert) for each item. Override it if the backend can write many values in
one call: persisting a channel writes all its connections, listeners and queues through it.

* **Parameters:**
  **items** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *T* *]*)

<a id="eric_sse.repository.InMemoryStorage.fetch_one"></a>

#### *async* fetch_one(key)

Return value correspondant to key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *T*

<a id="eric_sse.repository.InMemoryStorage.delete"></a>

#### *async* delete(key)

Idempotent deletion. Do not throw an error on invalid key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.InMemoryStorage.delete_many"></a>

#### *async* delete_many(keys)

Deletes the given keys, ignoring missing ones. Without keys it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some keys may have been deleted.

The default implementation calls [`delete()`](#eric_sse.repository.InMemoryStorage.delete) for each key. Override it if the backend can delete many keys in
one call: deleting a channel deletes all its connections, listeners and queues through it.

* **Parameters:**
  **keys** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.repository.PrefixedStorage"></a>

### *class* PrefixedStorage

Bases: [`KvStorage`](#eric_sse.repository.KvStorage)[`T`]

A namespaced view of another [`KvStorage`](#eric_sse.repository.KvStorage). All keys are prefixed with **prefix**.

Allows several repositories to share a single storage instance.
Prefixes of storages sharing the same instance must not be prefixes of each other.

<a id="eric_sse.repository.PrefixedStorage.__init__"></a>

#### \_\_init_\_(storage, prefix)

* **Parameters:**
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage))
  * **prefix** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.PrefixedStorage.fetch_by_prefix"></a>

#### *async* fetch_by_prefix(prefix)

Search by KV prefix. An empty prefix returns all items.

* **Parameters:**
  **prefix** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[*T*]

<a id="eric_sse.repository.PrefixedStorage.upsert"></a>

#### *async* upsert(key, value)

Updates or inserts a value given its corresponding key

* **Parameters:**
  * **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **value** (*T*)

<a id="eric_sse.repository.PrefixedStorage.upsert_many"></a>

#### *async* upsert_many(items)

Updates or inserts values, given by key. Without items it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some values may have been written.

The default implementation calls [`upsert()`](#eric_sse.repository.PrefixedStorage.upsert) for each item. Override it if the backend can write many values in
one call: persisting a channel writes all its connections, listeners and queues through it.

* **Parameters:**
  **items** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *T* *]*)

<a id="eric_sse.repository.PrefixedStorage.fetch_one"></a>

#### *async* fetch_one(key)

Return value correspondant to key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *T*

<a id="eric_sse.repository.PrefixedStorage.fetch_many"></a>

#### *async* fetch_many(keys)

Values of the given keys, by key. Missing keys are left out.

The default implementation calls [`fetch_one()`](#eric_sse.repository.PrefixedStorage.fetch_one) for each key. Override it if the backend can read many keys in
one call: loading a channel reads all its listeners and queues through it.

* **Parameters:**
  **keys** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *T*]

<a id="eric_sse.repository.PrefixedStorage.delete"></a>

#### *async* delete(key)

Idempotent deletion. Do not throw an error on invalid key

* **Parameters:**
  **key** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.PrefixedStorage.delete_many"></a>

#### *async* delete_many(keys)

Deletes the given keys, ignoring missing ones. Without keys it does nothing.

It doesn’t need to be atomic: if it fails or is cancelled, some keys may have been deleted.

The default implementation calls [`delete()`](#eric_sse.repository.PrefixedStorage.delete) for each key. Override it if the backend can delete many keys in
one call: deleting a channel deletes all its connections, listeners and queues through it.

* **Parameters:**
  **keys** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.repository.KvListenerRepository"></a>

### *class* KvListenerRepository

Bases: [`ListenerRepositoryInterface`](#eric_sse.interfaces.ListenerRepositoryInterface)[`L`]

Listener repository backed by a [`KvStorage`](#eric_sse.repository.KvStorage).

Listeners are stored as they are, keyed by connection id; serialization, if needed, is up to the storage.

* **Parameters:**
  * **storage**
  * **listener_factory** – Called by [`create()`](#eric_sse.repository.KvListenerRepository.create) to create a listener, e.g. a listener class.
    Defaults to [`MessageQueueListener`](entities.md#eric_sse.listener.MessageQueueListener).

<a id="eric_sse.repository.KvListenerRepository.__init__"></a>

#### \_\_init_\_(storage, listener_factory=<class 'eric_sse.listener.MessageQueueListener'>)

* **Parameters:**
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage) *[**L* *]*)
  * **listener_factory** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[* *]* *,* *L* *]*)

<a id="eric_sse.repository.KvListenerRepository.create"></a>

#### create()

Creates a new listener. It is not persisted.

* **Return type:**
  *L*

<a id="eric_sse.repository.KvListenerRepository.load"></a>

#### *async* load(connection_id)

Loads a listener given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *L*

<a id="eric_sse.repository.KvListenerRepository.load_many"></a>

#### *async* load_many(connection_ids)

Listeners of the given connections, by connection id. Missing ones are left out.
Calls [`load()`](#eric_sse.repository.KvListenerRepository.load) for each one: override it if they can be loaded together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *L*]

<a id="eric_sse.repository.KvListenerRepository.persist"></a>

#### *async* persist(connection_id, listener)

Persists listener and assign to connection.

* **Parameters:**
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **listener** (*L*)

<a id="eric_sse.repository.KvListenerRepository.persist_many"></a>

#### *async* persist_many(listeners)

Persists listeners, given by the id of the connection they belong to. If it fails, some may have been persisted.
Calls [`persist()`](#eric_sse.repository.KvListenerRepository.persist) for each one: override it if they can be written together.

* **Parameters:**
  **listeners** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *L* *]*)

<a id="eric_sse.repository.KvListenerRepository.delete"></a>

#### *async* delete(connection_id)

Deleted a listener given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.KvListenerRepository.delete_many"></a>

#### *async* delete_many(connection_ids)

Deletes the listeners of the given connections. If it fails, some may have been deleted.
Calls [`delete()`](#eric_sse.repository.KvListenerRepository.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.repository.KvQueueRepository"></a>

### *class* KvQueueRepository

Bases: [`QueueRepositoryInterface`](#eric_sse.interfaces.QueueRepositoryInterface)[`Q`]

Queue repository backed by a [`KvStorage`](#eric_sse.repository.KvStorage).

Queues are stored as they are, keyed by connection id; serialization, if needed, is up to the storage.

Each queue class decides what of its state is serialised. A durable queue keeps its messages in its own
backend and serialises only its identity and configuration (e.g. through `__getstate__`), because
messages are written by the queue itself on every push and pop.
[`InMemoryQueue`](entities.md#eric_sse.queues.InMemoryQueue) can’t be serialised: use it with a storage that keeps objects in process,
such as [`InMemoryStorage`](#eric_sse.repository.InMemoryStorage).

* **Parameters:**
  * **storage**
  * **queue_factory** – Called by [`create()`](#eric_sse.repository.KvQueueRepository.create) to create a queue. Defaults to [`InMemoryQueue`](entities.md#eric_sse.queues.InMemoryQueue).

<a id="eric_sse.repository.KvQueueRepository.__init__"></a>

#### \_\_init_\_(storage, queue_factory=<class 'eric_sse.queues.InMemoryQueue'>)

* **Parameters:**
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage) *[**Q* *]*)
  * **queue_factory** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[* *]* *,* *Q* *]*)

<a id="eric_sse.repository.KvQueueRepository.create"></a>

#### create()

Creates a new queue. It is not persisted.

* **Return type:**
  *Q*

<a id="eric_sse.repository.KvQueueRepository.load"></a>

#### *async* load(connection_id)

Loads a queue given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *Q*

<a id="eric_sse.repository.KvQueueRepository.load_many"></a>

#### *async* load_many(connection_ids)

Queues of the given connections, by connection id. Missing ones are left out.
Calls [`load()`](#eric_sse.repository.KvQueueRepository.load) for each one: override it if they can be loaded together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *Q*]

<a id="eric_sse.repository.KvQueueRepository.persist"></a>

#### *async* persist(connection_id, queue)

Persists queue and assign to connection.

* **Parameters:**
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **queue** (*Q*)

<a id="eric_sse.repository.KvQueueRepository.persist_many"></a>

#### *async* persist_many(queues)

Persists queues, given by the id of the connection they belong to. If it fails, some may have been persisted.
Calls [`persist()`](#eric_sse.repository.KvQueueRepository.persist) for each one: override it if they can be written together.

* **Parameters:**
  **queues** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *Q* *]*)

<a id="eric_sse.repository.KvQueueRepository.delete"></a>

#### *async* delete(connection_id)

Deletes a queue given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.KvQueueRepository.delete_many"></a>

#### *async* delete_many(connection_ids)

Deletes the queues of the given connections. If it fails, some may have been deleted.
Calls [`delete()`](#eric_sse.repository.KvQueueRepository.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.repository.ChannelRepository"></a>

### *class* ChannelRepository

Bases: [`ChannelRepositoryInterface`](#eric_sse.interfaces.ChannelRepositoryInterface)[`C`]

Persists channels of a given class, using their [`to_dict()`](entities.md#eric_sse.entities.AbstractChannel.to_dict) and
[`from_dict()`](entities.md#eric_sse.entities.AbstractChannel.from_dict) methods.

Channels it builds get [`connections_repository`](#eric_sse.repository.ChannelRepository.connections_repository) as **connections_factory**,
so that new connections are created by the persistence layer.

Operations on the same channel run one at a time, in the order they are called, e.g. a channel deleted while it is
being persisted leaves nothing in the storage. Those on different channels don’t wait for each other. This doesn’t
cover other processes, other repository objects, even on the same storage, and direct use of
[`connections_repository`](#eric_sse.repository.ChannelRepository.connections_repository).

If an operation fails or is cancelled, part of it may have been done: repeat it, or delete the channel. Meanwhile the
channel is loaded without the connections that are not completely stored. There is an exception: if a connection that
replaced another one with the same id was being persisted, it may be loaded with its new listener and the old queue, so
repeat [`persist()`](#eric_sse.repository.ChannelRepository.persist) with the channel in memory before loading it.

* **Parameters:**
  * **storage** – Storage for channels configuration.
  * **connections_repository**
  * **channel_class** – Class of channels this repository creates, loads and persists, e.g. [`SSEChannel`](prefabs.md#eric_sse.prefabs.SSEChannel).
  * **queuing_error_handlers** – Registered on every channel created or loaded, see [`add_queuing_error_handler()`](entities.md#eric_sse.entities.AbstractChannel.add_queuing_error_handler).
  * **listener_error_handlers** – Registered on every channel created or loaded, see [`add_listener_error_handler()`](entities.md#eric_sse.entities.AbstractChannel.add_listener_error_handler).

<a id="eric_sse.repository.ChannelRepository.__init__"></a>

#### \_\_init_\_(storage, connections_repository, channel_class, queuing_error_handlers=(), listener_error_handlers=())

* **Parameters:**
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage))
  * **connections_repository** ([*ConnectionRepositoryInterface*](#eric_sse.interfaces.ConnectionRepositoryInterface))
  * **channel_class** ([*type*](https://docs.python.org/3/builtins/functions.html#type) *[**C* *]*)
  * **queuing_error_handlers** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*QueuingErrorHandler*](handlers.md#eric_sse.handlers.QueuingErrorHandler) *]*)
  * **listener_error_handlers** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*ListenerErrorHandler*](handlers.md#eric_sse.handlers.ListenerErrorHandler) *]*)

<a id="eric_sse.repository.ChannelRepository.connections_repository"></a>

#### *property* connections_repository *: [ConnectionRepositoryInterface](#eric_sse.interfaces.ConnectionRepositoryInterface)*

Repository to be used to persist connections. It is also the connections factory injected into the channels it builds.

<a id="eric_sse.repository.ChannelRepository.create"></a>

#### create(channel_data)

Creates a channel. It is not persisted.

* **Parameters:**
  **channel_data** ([*dict*](https://docs.python.org/3/builtins/stdtypes.html#dict)) – Constructor parameters of **channel_class**, except **connections_factory**.
* **Return type:**
  *C*

<a id="eric_sse.repository.ChannelRepository.load_all"></a>

#### *async* load_all()

Loads all channels, one at a time. Those deleted meanwhile are left out.

* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[*C*]

<a id="eric_sse.repository.ChannelRepository.load_ids"></a>

#### *async* load_ids()

Ids of all channels, without loading their connections.

* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]

<a id="eric_sse.repository.ChannelRepository.load_one"></a>

#### *async* load_one(channel_id)

Loads a channel given its id

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *C*

<a id="eric_sse.repository.ChannelRepository.persist"></a>

#### *async* persist(channel)

Persists channel configuration and its connections, as they are when its turn comes: connections added or removed
meanwhile need another call. Raises a TypeError if channel is not exactly of **channel_class**.

* **Parameters:**
  **channel** (*C*)

<a id="eric_sse.repository.ChannelRepository.delete"></a>

#### *async* delete(channel_id)

Deletes channel configuration and its connections. Idempotent.

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.ConnectionRepository"></a>

### *class* ConnectionRepository

Bases: [`ConnectionRepositoryInterface`](#eric_sse.interfaces.ConnectionRepositoryInterface)

Concrete Connection Repository

Relies on [`KvStorage`](#eric_sse.repository.KvStorage) abstraction for final writes of connections data, and on
correspondant repositories for related objects ones.

<a id="eric_sse.repository.ConnectionRepository.__init__"></a>

#### \_\_init_\_(storage, listeners_repository, queues_repository)

* **Parameters:**
  * **storage** ([*KvStorage*](#eric_sse.repository.KvStorage))
  * **listeners_repository** ([*ListenerRepositoryInterface*](#eric_sse.interfaces.ListenerRepositoryInterface))
  * **queues_repository** ([*QueueRepositoryInterface*](#eric_sse.interfaces.QueueRepositoryInterface))

<a id="eric_sse.repository.ConnectionRepository.create"></a>

#### create(listener=None)

Creates a connection. Listener, if not provided, and queue are created by the corresponding repositories.

* **Parameters:**
  **listener** ([*MessageQueueListener*](entities.md#eric_sse.listener.MessageQueueListener) *|* *None*)
* **Return type:**
  [*Connection*](entities.md#eric_sse.connection.Connection)

<a id="eric_sse.repository.ConnectionRepository._channel_prefix"></a>

#### *static* \_channel_prefix(channel_id)

Key prefix of a channel’s connections. The id is encoded so that it can’t contain the separator: otherwise channel `a` would match the connections of channel `a:b`.

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [str](https://docs.python.org/3/builtins/stdtypes.html#str)

<a id="eric_sse.repository.ConnectionRepository.load_ids"></a>

#### *async* load_ids(channel_id)

Ids of the connections managed by a given channel, without loading their listeners and queues.

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]

<a id="eric_sse.repository.ConnectionRepository.load_all"></a>

#### *async* load_all(channel_id)

Loads all connections managed by a given channel

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[*Connection*](entities.md#eric_sse.connection.Connection)]

<a id="eric_sse.repository.ConnectionRepository.load_one"></a>

#### *async* load_one(channel_id, connection_id)

Loads a connection given the connection and channel id it belongs to.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [*Connection*](entities.md#eric_sse.connection.Connection)

<a id="eric_sse.repository.ConnectionRepository.persist"></a>

#### *async* persist(channel_id, connection)

Persists a connection and assign it to a channel.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection** ([*Connection*](entities.md#eric_sse.connection.Connection))

<a id="eric_sse.repository.ConnectionRepository.persist_many"></a>

#### *async* persist_many(channel_id, connections)

Persists connections and assigns them to a channel. If it fails or is cancelled, part of it may have been done:
what is stored must still be found by [`load_ids()`](#eric_sse.repository.ConnectionRepository.load_ids), or it could never be deleted.
Calls [`persist()`](#eric_sse.repository.ConnectionRepository.persist) for each one: override it if they can be written together.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connections** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*Connection*](entities.md#eric_sse.connection.Connection) *]*)

<a id="eric_sse.repository.ConnectionRepository.delete"></a>

#### *async* delete(channel_id, connection_id)

Deletes a connection given the connection and channel id it belongs to.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.repository.ConnectionRepository.delete_many"></a>

#### *async* delete_many(channel_id, connection_ids)

Deletes connections of a channel. If it fails or is cancelled, part of it may have been done: [`load_ids()`](#eric_sse.repository.ConnectionRepository.load_ids)
must still find the connections that are not completely deleted.
Calls [`delete()`](#eric_sse.repository.ConnectionRepository.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="module-eric_sse.interfaces"></a>

<a id="interoperability"></a>

## Interoperability

<a id="eric_sse.interfaces.QueueRepositoryInterface"></a>

### *class* QueueRepositoryInterface

Bases: [`ABC`](https://docs.python.org/3/library/abc.html#abc.ABC), [`Generic`](https://docs.python.org/3/library/typing.html#typing.Generic)[`Q`]

Generic in the class of queues it creates, loads and persists.

<a id="eric_sse.interfaces.QueueRepositoryInterface.create"></a>

#### *abstractmethod* create()

Creates a new queue. It is not persisted.

* **Return type:**
  *Q*

<a id="eric_sse.interfaces.QueueRepositoryInterface.load"></a>

#### *abstractmethod async* load(connection_id)

Loads a queue given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *Q*

<a id="eric_sse.interfaces.QueueRepositoryInterface.load_many"></a>

#### *async* load_many(connection_ids)

Queues of the given connections, by connection id. Missing ones are left out.
Calls [`load()`](#eric_sse.interfaces.QueueRepositoryInterface.load) for each one: override it if they can be loaded together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *Q*]

<a id="eric_sse.interfaces.QueueRepositoryInterface.persist"></a>

#### *abstractmethod async* persist(connection_id, queue)

Persists queue and assign to connection.

* **Parameters:**
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **queue** (*Q*)

<a id="eric_sse.interfaces.QueueRepositoryInterface.persist_many"></a>

#### *async* persist_many(queues)

Persists queues, given by the id of the connection they belong to. If it fails, some may have been persisted.
Calls [`persist()`](#eric_sse.interfaces.QueueRepositoryInterface.persist) for each one: override it if they can be written together.

* **Parameters:**
  **queues** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *Q* *]*)

<a id="eric_sse.interfaces.QueueRepositoryInterface.delete"></a>

#### *abstractmethod async* delete(connection_id)

Deletes a queue given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.interfaces.QueueRepositoryInterface.delete_many"></a>

#### *async* delete_many(connection_ids)

Deletes the queues of the given connections. If it fails, some may have been deleted.
Calls [`delete()`](#eric_sse.interfaces.QueueRepositoryInterface.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.interfaces.ListenerRepositoryInterface"></a>

### *class* ListenerRepositoryInterface

Bases: [`ABC`](https://docs.python.org/3/library/abc.html#abc.ABC), [`Generic`](https://docs.python.org/3/library/typing.html#typing.Generic)[`L`]

Generic in the class of listeners it creates, loads and persists.

<a id="eric_sse.interfaces.ListenerRepositoryInterface.create"></a>

#### *abstractmethod* create()

Creates a new listener. It is not persisted.

* **Return type:**
  *L*

<a id="eric_sse.interfaces.ListenerRepositoryInterface.load"></a>

#### *abstractmethod async* load(connection_id)

Loads a listener given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *L*

<a id="eric_sse.interfaces.ListenerRepositoryInterface.load_many"></a>

#### *async* load_many(connection_ids)

Listeners of the given connections, by connection id. Missing ones are left out.
Calls [`load()`](#eric_sse.interfaces.ListenerRepositoryInterface.load) for each one: override it if they can be loaded together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)
* **Return type:**
  [dict](https://docs.python.org/3/builtins/stdtypes.html#dict)[[str](https://docs.python.org/3/builtins/stdtypes.html#str), *L*]

<a id="eric_sse.interfaces.ListenerRepositoryInterface.persist"></a>

#### *abstractmethod async* persist(connection_id, listener)

Persists listener and assign to connection.

* **Parameters:**
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **listener** (*L*)

<a id="eric_sse.interfaces.ListenerRepositoryInterface.persist_many"></a>

#### *async* persist_many(listeners)

Persists listeners, given by the id of the connection they belong to. If it fails, some may have been persisted.
Calls [`persist()`](#eric_sse.interfaces.ListenerRepositoryInterface.persist) for each one: override it if they can be written together.

* **Parameters:**
  **listeners** ([*Mapping*](https://docs.python.org/3/library/typing.html#typing.Mapping) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *,* *L* *]*)

<a id="eric_sse.interfaces.ListenerRepositoryInterface.delete"></a>

#### *abstractmethod async* delete(connection_id)

Deleted a listener given the connection id it belongs to.

* **Parameters:**
  **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.interfaces.ListenerRepositoryInterface.delete_many"></a>

#### *async* delete_many(connection_ids)

Deletes the listeners of the given connections. If it fails, some may have been deleted.
Calls [`delete()`](#eric_sse.interfaces.ListenerRepositoryInterface.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.interfaces.ConnectionRepositoryInterface"></a>

### *class* ConnectionRepositoryInterface

Bases: [`ConnectionsFactory`](entities.md#eric_sse.connection.ConnectionsFactory), [`ABC`](https://docs.python.org/3/library/abc.html#abc.ABC)

Persists connections, and creates them using its listeners and queues repositories.

Channel repositories inject it as **connections_factory** into the channels they build.

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.queues_repository"></a>

#### *abstract property* queues_repository *: [QueueRepositoryInterface](#eric_sse.interfaces.QueueRepositoryInterface)*

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.listeners_repository"></a>

#### *abstract property* listeners_repository *: [ListenerRepositoryInterface](#eric_sse.interfaces.ListenerRepositoryInterface)*

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.load_ids"></a>

#### *abstractmethod async* load_ids(channel_id)

Ids of the connections managed by a given channel, without loading their listeners and queues.

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.load_all"></a>

#### *abstractmethod async* load_all(channel_id)

Loads all connections managed by a given channel

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[*Connection*](entities.md#eric_sse.connection.Connection)]

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.load_one"></a>

#### *abstractmethod async* load_one(channel_id, connection_id)

Loads a connection given the connection and channel id it belongs to.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  [*Connection*](entities.md#eric_sse.connection.Connection)

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.persist"></a>

#### *abstractmethod async* persist(channel_id, connection)

Persists a connection and assign it to a channel.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection** ([*Connection*](entities.md#eric_sse.connection.Connection))

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.persist_many"></a>

#### *async* persist_many(channel_id, connections)

Persists connections and assigns them to a channel. If it fails or is cancelled, part of it may have been done:
what is stored must still be found by [`load_ids()`](#eric_sse.interfaces.ConnectionRepositoryInterface.load_ids), or it could never be deleted.
Calls [`persist()`](#eric_sse.interfaces.ConnectionRepositoryInterface.persist) for each one: override it if they can be written together.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connections** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*Connection*](entities.md#eric_sse.connection.Connection) *]*)

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.delete"></a>

#### *abstractmethod async* delete(channel_id, connection_id)

Deletes a connection given the connection and channel id it belongs to.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.interfaces.ConnectionRepositoryInterface.delete_many"></a>

#### *async* delete_many(channel_id, connection_ids)

Deletes connections of a channel. If it fails or is cancelled, part of it may have been done: [`load_ids()`](#eric_sse.interfaces.ConnectionRepositoryInterface.load_ids)
must still find the connections that are not completely deleted.
Calls [`delete()`](#eric_sse.interfaces.ConnectionRepositoryInterface.delete) for each one: override it if they can be deleted together.

* **Parameters:**
  * **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
  * **connection_ids** ([*Iterable*](https://docs.python.org/3/library/typing.html#typing.Iterable) *[*[*str*](https://docs.python.org/3/builtins/stdtypes.html#str) *]*)

<a id="eric_sse.interfaces.ChannelRepositoryInterface"></a>

### *class* ChannelRepositoryInterface

Bases: [`ABC`](https://docs.python.org/3/library/abc.html#abc.ABC), [`Generic`](https://docs.python.org/3/library/typing.html#typing.Generic)[`C`]

Generic in the class of channels it handles.

<a id="eric_sse.interfaces.ChannelRepositoryInterface.connections_repository"></a>

#### *abstract property* connections_repository *: [ConnectionRepositoryInterface](#eric_sse.interfaces.ConnectionRepositoryInterface)*

Repository to be used to persist connections. It is also the connections factory injected into the channels it builds.

<a id="eric_sse.interfaces.ChannelRepositoryInterface.load_all"></a>

#### *abstractmethod async* load_all()

Loads all channels

* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[*C*]

<a id="eric_sse.interfaces.ChannelRepositoryInterface.load_ids"></a>

#### *async* load_ids()

Ids of all channels. Loads the channels: override it if ids can be read alone.

* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[str](https://docs.python.org/3/builtins/stdtypes.html#str)]

<a id="eric_sse.interfaces.ChannelRepositoryInterface.load_one"></a>

#### *abstractmethod async* load_one(channel_id)

Loads a channel given its id

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  *C*

<a id="eric_sse.interfaces.ChannelRepositoryInterface.persist"></a>

#### *abstractmethod async* persist(channel)

Persists a channel

* **Parameters:**
  **channel** (*C*)

<a id="eric_sse.interfaces.ChannelRepositoryInterface.delete"></a>

#### *abstractmethod async* delete(channel_id)

Deletes a channel given its id

* **Parameters:**
  **channel_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))

<a id="eric_sse.interfaces.ChannelRepositoryInterface.create"></a>

#### *abstractmethod* create(channel_data)

Creates a new channel and configures it depending on channel_data.

* **Parameters:**
  **channel_data** ([*dict*](https://docs.python.org/3/builtins/stdtypes.html#dict))
* **Return type:**
  *C*
