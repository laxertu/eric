<a id="upgrading-to-4-0"></a>

# Upgrading to 4.0

In version 4, everything that may wait for a backend is async. There is one version of each method, and one rule: **if you
await it, it may wait for a backend; if it is a plain method, it never does.**

For most applications, upgrading means adding `await` and `async`. Steps 1, 2 and 7 are for everybody. Skip the others if
you don’t use what they are about. Channels stored with version 3.2 can be loaded: the format hasn’t changed.

There is one exception: a stored [`ProfiledListener`](reference/profiling.md#eric_sse.profiling.ProfiledListener) whose listener is now a
[`DataProcessingListener`](reference/prefabs.md#eric_sse.prefabs.DataProcessingListener) (step 3). Messages are processed, but each one reports an
`AttributeError`. Register a new `ProfiledListener` and persist the channel again.

#### WARNING
**eric-redis-queues and eric-api don’t support version 4 yet.** If you use them, stay on version 3 for now:
`pip install "eric-sse<4"`. The documentation of version 3 is in the
[archive](https://github.com/laxertu/eric/tree/master/docs_archive).

<a id="what-fails-silently"></a>

## What fails silently

Most mistakes raise an error at once. These don’t:

* **A call without its** `await` **does nothing.** The message is not sent, or the channel is not stored, and Python only
  shows a `RuntimeWarning: coroutine ... was never awaited`. `if queue.ack(message_id):` is always true, and acknowledges
  nothing.
* **Calls in a thread do nothing either.** `await asyncio.to_thread(channel.broadcast, message)`, recommended for version 3
  with remote backends, must become `await channel.broadcast(message)`.
* **A plain** `on_message` **runs, but then every message is reported as a listener error.** The same happens with error
  handlers: they run, and are logged as failed.

Step 7 shows how to find the first two with your tests. For the last one, search your code for `def on_message` and
`def handle_` without `async`.

<a id="steps"></a>

## Steps

**1. Await what sends, delivers and stores**

```python
# Before
def notify(channel, connection_id, message):
    channel.dispatch(connection_id, message)
    channel.broadcast(message)
    received = channel.deliver_next(connection_id)

    repository.persist(channel)
    channel = repository.load_one(channel.id)

# After
async def notify(channel, connection_id, message):
    await channel.dispatch(connection_id, message)
    await channel.broadcast(message)
    received = await channel.wait_next(connection_id, 0)

    await repository.persist(channel)
    channel = await repository.load_one(channel.id)
```

`dispatch_async` is now `dispatch`. `add_connection`, `remove_connection`, `listener.start()`, `listener.stop()`
and `repository.create()` are still plain methods.

Channel hooks are plain too, so they can’t await a `dispatch`. If your `on_connection_added` sends a message, send it
after `add_connection` returns instead.

**2. Make listeners and error handlers async**

```python
# Before
class MyListener(MessageQueueListener):
    def on_message(self, msg):
        save(msg)

# After
class MyListener(MessageQueueListener):
    async def on_message(self, msg):
        await asyncio.to_thread(save, msg)  # Or just save(msg), if it doesn't block
```

Do the same with `handle_push_error`, `handle_pop_error` and `handle_on_message_error`, and await `super()` if you call
it.

**3. Move the work of** `process_queue` **to** `process`

Only if you use [`DataProcessingChannel`](reference/prefabs.md#eric_sse.prefabs.DataProcessingChannel). `process` is a plain method, as it runs in an executor:

```python
# Before
class Worker(MessageQueueListener):
    def on_message(self, msg):
        heavy_work(msg)

# After
class Worker(DataProcessingListener):
    def process(self, msg):
        heavy_work(msg)
```

**4. Send from other threads through the event loop**

[`InMemoryQueue`](reference/entities.md#eric_sse.queues.InMemoryQueue) is not thread-safe any more:

```python
# Before, in another thread
channel.dispatch(connection_id, message)

# After. loop is the one where the channel is used
asyncio.run_coroutine_threadsafe(channel.dispatch(connection_id, message), loop)
```

**5. Update your own queues and storages**

A queue has two required methods instead of up to four:

```python
# Before
class MyQueue(Queue):
    def push(self, message): ...
    async def push_async(self, message): ...
    def pop(self, timeout=0): ...
    async def wait_pop(self, timeout): ...

# After
class MyQueue(Queue):
    async def push(self, message): ...
    async def pop(self, timeout=0): ...
```

Make all the methods of a [`KvStorage`](reference/persistence.md#eric_sse.repository.KvStorage) `async def` too. `fetch_by_prefix` must return a list.

The library no longer runs your blocking code in threads. If your client blocks, read [Writing a queue or a storage](docs.md#writing-a-backend) first:
`asyncio.to_thread` alone is not enough.

**6. Run contracts with** `IsolatedAsyncioTestCase`

```python
# Before
class MyStorageTestCase(ChannelRepositoryContract, TestCase): ...

# After
class MyStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase): ...
```

**7. Look for forgotten awaits**

Run your tests so that a forgotten `await` makes them fail:

```default
pytest -W error::RuntimeWarning -W error::pytest.PytestUnraisableExceptionWarning
```

Both options are needed. With the first one alone pytest shows a warning, but tests pass. With `unittest`, tests
pass in any case: search their output for `was never awaited`.

<a id="all-the-changes"></a>

## All the changes

| Before                                                                            | Now                                                                                                             |
|-----------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------|
| **Channels and listeners**                                                        |                                                                                                                 |
| `channel.dispatch(...)`, `channel.broadcast(...)`                                 | `await` them                                                                                                    |
| `await channel.dispatch_async(...)`                                               | `await channel.dispatch(...)`                                                                                   |
| `channel.deliver_next(id)`                                                        | `await channel.wait_next(id, 0)`                                                                                |
| `broadcast` calls `before_dispatch` for each connection just before its push      | It calls it for all of them before the first push                                                               |
| `def on_message`                                                                  | `async def on_message`                                                                                          |
| `on_message` used by `process_queue`                                              | Extend `DataProcessingListener` and implement `process`. Other listeners raise a `TypeError`                    |
| `process_queue` takes all the messages from the queue at once                     | At most `max_workers` at a time: if you stop early, the others stay in the queue                                |
| `listener.dispatch_to(...)` in distributed applications                           | `await` it. Actions are still plain functions                                                                   |
| A stream goes on after its connection is replaced by another one with the same id | It ends with an `InvalidConnectionException`, and so does `process_queue`                                       |
| `on_message` can’t be interrupted                                                 | A client that leaves cancels it, and its message is lost unless the queue is a `ReliableQueue`                  |
| `_pop_next` and `_on_listener_error`, for channel subclasses                      | `await` them                                                                                                    |
| **Error handlers**                                                                |                                                                                                                 |
| `def handle_push_error`, `handle_pop_error`, `handle_on_message_error`            | `async def`                                                                                                     |
| `DeadLetterHandler._dead_letter`                                                  | `async def`                                                                                                     |
| **Queues**                                                                        |                                                                                                                 |
| `Queue.push`, `pop` and `push_to_many`                                            | `async def`                                                                                                     |
| `Queue.push_async`, `Queue.wait_pop`                                              | Removed: use `push` and `pop(timeout)`                                                                          |
| `InMemoryQueue` used from several threads                                         | Not thread-safe: use `asyncio.run_coroutine_threadsafe`                                                         |
| `ReliableQueue`: `ack`, `nack`, `requeue_expired`, `in_flight`                    | `await` them                                                                                                    |
| `ReliableQueue.pop` looks for expired messages every time                         | At most once per second, or per `visibility_timeout` if it’s shorter: call `requeue_expired()` to do it at once |
| **Persistence**                                                                   |                                                                                                                 |
| Methods of `KvStorage` and of all the repositories, except `create`               | `async def`                                                                                                     |
| `load_all`, `load_ids` and `fetch_by_prefix` return an iterable                   | They return a list                                                                                              |
| **Profiling**                                                                     |                                                                                                                 |
| `ProfiledQueue.wait_pop_stats`                                                    | `pop_stats`                                                                                                     |
| `ProfiledListener.on_message_stats`, for processed messages                       | `process_stats`                                                                                                 |
| **Contracts**                                                                     |                                                                                                                 |
| Mixed with `TestCase`                                                             | `IsolatedAsyncioTestCase`                                                                                       |

What’s new is in the [Changelog](changelog.md).
