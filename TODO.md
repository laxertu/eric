# TODO

From the design review of 3.1.0 (2026-12-26). Line numbers refer to that version. Items were reproduced with a script,
unless marked *(read only)*. Each bug fix needs a regression test: the 3.1.0 suite passes with all of them present.
The bugs to fix first were fixed in 3.1.1.

## Version 4.0.0

Found while making `dispatch`, `broadcast` and `on_message` async (2026-12-31).

- **A message is lost if its stream is cancelled during `on_message`**, e.g. because the client left, unless its queue is
  a `ReliableQueue`. Before 4.0.0 `on_message` couldn't be interrupted. Documented in `wait_next` and tested: decide
  whether that is enough.
- **`MessageQueueListener.processor()` puts a data processing detail in the base listener**. It is there so that
  `ProfiledListener` can wrap a `DataProcessingListener`. Accepted for now: look for a simpler way if more wrappers or
  kinds of listener appear.
- **Cancelling the task of `SocketServer.main()` leaves the server running and its socket file behind**: the clean-up is not
  in a `finally`. Not fixed.
- **`SocketServer.shutdown()` can hang on Python 3.12 and later** if a client connects at that very moment. Not fixed.
- **On Python 3.10, `SocketClient.send_payload` leaks a connection** if it is cancelled while the server doesn't answer. Not
  fixed.

### Performance

Analysis of 2027-01-01, on Python 3.10. Against 3.2.0, async adds no high overhead in memory: streams are about 15%
faster, `dispatch` 11% slower (0.81 to 0.90 µs), a broadcast to 1000 connections 7%, and `persist()` and `delete()` of
300 connections 25% and 20% (0.51 to 0.64 ms, 0.45 to 0.54 ms). Not measured: a real Redis, and other Python versions.
To do, most important first:

- **`persist()` and `delete()` make 3 calls per connection**: 902 calls and 1 s with 300 connections and 1 ms of
  latency, also if nothing has changed. Loading the same channel takes 4 calls and 7 ms. Add `upsert_many` and
  `delete_many` to `KvStorage`, with defaults, as `fetch_many`. Better in 4.0.0, as it extends the storage contract.
- **`ReliableQueue.pop()` reads all the messages in flight**, to find the expired ones: 2.8 µs with none, 110 with 1000,
  1006 with 10000. A remote storage also has to send them all every time. Look for them at most once per second or so:
  an expired message may then be delivered again that much later.
- **`InMemoryStorage.fetch_by_prefix()` walks all the keys**: persisting a channel of 10 connections takes 31 µs if it
  is the only one, and 1244 with 1000 channels stored.
- **Debug messages are built even if nobody reads them**: about 17% of `dispatch` (0.90 to 0.75 µs without them). Pass
  the values as arguments of `logger.debug`, or check the level first.
- **A connection takes 1198 bytes in memory**, 738 in 3.2.0. Accepted: 0.5 MB more per 1000 connections.

## Other bugs

- `SocketServer`: a client that leaves an idle stream is noticed only at the next message (needs a heartbeat).
- `prefabs.py:129`: `process_queue()` blocks the event loop if the consumer stops early, and messages already popped are
  lost. Pop at most `max_workers` messages at a time, and shut the executor down without blocking.
- `clients.py:28`: `stream()` raises `ValueError` on lines over 64 KiB, and yields a final empty string.
- `servers.py:145`: the socket client can't tell errors from results, e.g. `register()` on an unknown channel returns the
  error text as a connection id. A response envelope changes the wire format: **breaking**, unless clients opt in.
- `servers.py:206`: `SocketServer.main()` fails outside the main thread, leaving its socket file behind, and can't be
  restarted after a shutdown. *(read only)* It also takes over the application's SIGINT / SIGTERM handlers.
- `repository.py:48`: `InMemoryStorage({})` ignores the caller's dict (`items or {}`).
- `exception.py:43`: `ItemNotFound` has an empty message when raised with `key=`.

## Design

- **SSE `retry` defaults to 5 ms** (`prefabs.py:30`). It is the browser's reconnection delay, so clients could flood a
  restarting server. Use about 3000, and fix the docs that call it "channel time out". Persisted channels keep their value.
- **Pickle is the only persistence format shown**: consider optional `to_dict` / `from_dict` for messages and listeners.
  The security warning was added in 3.1.1.
- **No `py.typed`**: type checkers ignore the installed package's hints. Add it, and a type check in CI.
- **Importing the library configures logging** (`__init__.py:5`): applications see lines twice. Attach a `NullHandler` only.
- **Deleting a channel leaves its messages in durable queues**: add an optional `Queue.clear()`, called by
  `KvQueueRepository.delete`.
- **The default `wait_pop` takes one thread per idle stream**: with 200 idle streams on 16 threads, a message took 10.5 s.
  Document the limit, and recommend a native `wait_pop`.

## Found while adding async dispatch and batches (3.2.0)

Bugs and risks:

- **`ChannelRepository.persist()` deletes connections added by other processes**: it removes the stored ones that its own
  copy of the channel doesn't have, and that copy may be old. eric-api avoids it by persisting single connections. Remove
  only what was removed from the channel itself, or at least warn in the docs.
- **A queue subclass that only overrides `push` can be bypassed**: if its parent has its own `push_async` or
  `push_to_many`, those are used instead. Documented, but easy to miss: consider a check in `QueueContract`.

Pending:

- **Deduplication in `ReliableQueue`**, opt-in and off by default: drop a message pushed twice with the same id. Discussed on
  2026-12-27, not designed in detail. eric-api would need message ids, see its `TODO.md`.
- **Docs: two search boxes** on wide screens since sphinx-book-theme 1.4.0, one in the top bar and one in the sidebar.

## When Python 3.10 support is dropped

3.10 reached end of life in October 2026. From 3.11 the standard library has structured concurrency, so there is no need
to migrate to anyio (evaluated on 2026-12-27: it would add the first runtime dependency and break the `wait_pop` contract).

- Use `asyncio.timeout` instead of `asyncio.wait_for` in `InMemoryQueue.wait_pop`.
- Use `asyncio.TaskGroup` for new code that runs several tasks. Don't `yield` inside one: `process_queue()` is an async
  generator, so it can't just be wrapped in it.
- Remove the `python = ">=3.11.5"` markers of the docs tools in `pyproject.toml`, if the new minimum version covers them.

## Security alerts still open

Dependabot alerts left after #66 (2026-12-27), all in the docs tools: users of the library are not affected.

- **docutils, #73 (LaTeX writer) and #74 (image alt text in HTML)**: fixed in 0.23.1, that needs Sphinx 9.2 and so
  Python 3.13 to build the docs. #73 can be dismissed as "vulnerable code is not used": no LaTeX docs are built.
- **Pillow, #75 (`ImageMath`)**: no patched version yet. Update when there is one, or dismiss it for the same reason: no
  docs tool uses `ImageMath`.
