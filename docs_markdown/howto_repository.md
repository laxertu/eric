<a id="how-to-test-a-custom-channel-repository"></a>

# How to test a custom channel repository

You wrote your own persistence part, e.g. a [`KvStorage`](reference/persistence.md#eric_sse.repository.KvStorage) for your database, or a
listeners or queues repository, and you want to know whether eric can rely on it. Test it against
[`ChannelRepositoryContract`](reference/contracts.md#eric_sse.contracts.repository.ChannelRepositoryContract): the use cases every channel repository has to
satisfy, whatever its parts. Your part is valid when all of them pass.

The library tests its own [`InMemoryStorage`](reference/persistence.md#eric_sse.repository.InMemoryStorage) this way, and so will you.

<a id="start-from-the-library-s-test-case"></a>

## 1. Start from the library’s test case

This is the whole test of [`InMemoryStorage`](reference/persistence.md#eric_sse.repository.InMemoryStorage):

```python
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.prefabs import SSEChannel
from eric_sse.repository import InMemoryStorage
from eric_sse.contracts.repository import ChannelRepositoryContract


class InMemoryStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, InMemoryStorage())

    def channel_data(self) -> dict:
        return {'stream_delay_seconds': 1, 'retry_timeout_milliseconds': 10}
```

You extend [`ChannelRepositoryContract`](reference/contracts.md#eric_sse.contracts.repository.ChannelRepositoryContract) together with
`unittest.IsolatedAsyncioTestCase`, and implement two methods:

* `create_builder()` returns a [`ChannelRepositoryBuilder`](reference/persistence.md#eric_sse.builder.ChannelRepositoryBuilder) that uses your part. The
  contract builds the repository under test from it, once per test.
* `channel_data()` returns the data the repository’s `create` needs to create a channel of the builder’s channel
  class. Leave `channel_id` out: the tests that need given ids add them.

The contract is not a `TestCase` itself, so your test runner only collects your class. Its tests are async: with a plain
`TestCase`, that would not run them, defining your class raises a `TypeError`.

<a id="put-your-part-in-the-builder"></a>

## 2. Put your part in the builder

Write the same class for your part. What `create_builder()` returns depends on what you replace:

```python
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.contracts.repository import ChannelRepositoryContract
from eric_sse.prefabs import SSEChannel

from my_package import MyStorage


class MyStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        # A storage for everything: channels, connections, listeners and queues
        return ChannelRepositoryBuilder(SSEChannel, MyStorage())

    def channel_data(self) -> dict:
        return {'retry_timeout_milliseconds': 10}
```

To test only some parts, keep the defaults for the others and give the builder yours:

* `.channels(storage)` or `.connections(storage)`: a storage for channels or connections only;
* `.listeners_repository(repository)` or `.queues_repository(repository)`: your own listeners or queues
  repository;
* `.listeners(factory)` or `.queues(factory)`: the listeners or queues your repositories create, e.g. a durable
  queue.

If you persist your own channel class, build with it, `ChannelRepositoryBuilder(MyChannel, ...)`, and return its
constructor arguments from `channel_data()`.

<a id="start-every-test-from-empty-storage"></a>

## 3. Start every test from empty storage

Some use cases check that the repository returns *exactly* what was persisted, so leftovers of a previous test make
them fail. `InMemoryStorage` is new for every test. With a database or a file, clean up around each test:

```python
class MyStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
    def setUp(self):
        self.database = create_test_database()

    def tearDown(self):
        self.database.drop()

    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, MyStorage(self.database))
```

If cleaning up needs `await`, use `asyncSetUp` and `asyncTearDown`.

If cleaning up is not possible, e.g. a shared server, give each builder its own namespace instead, such as a random
key prefix.

<a id="run-it"></a>

## 4. Run it

Run it as any other test:

```default
pytest test_my_storage.py
```

and a single use case with:

```default
pytest test_my_storage.py::MyStorageTestCase::test_deleting_a_channel_twice_does_not_fail
```

<a id="read-the-failures"></a>

## 5. Read the failures

Each test is a use case, and its name says what your part must do:

| Test                                                                       | What it requires                                                                                                                |
|----------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------|
| `test_persisted_channels_are_returned_by_load_all_and_load_one`            | Persisted channels can be loaded, all together or by id, and nothing else is returned.                                          |
| `test_channel_configuration_is_returned_after_reload`                      | A reloaded channel has the configuration it was persisted with.                                                                 |
| `test_registered_listeners_are_returned_after_reload`                      | A reloaded channel has the connections it was persisted with.                                                                   |
| `test_persisted_connection_parts_are_returned_by_their_repositories`       | A persisted connection, its listener and its queue, pending messages included, can be loaded back.                              |
| `test_messages_are_kept_per_listener`                                      | Pending messages are kept for their own connection only.                                                                        |
| `test_connections_removed_from_a_channel_are_deleted_on_persist`           | Persisting a channel deletes the connections removed from it, listeners and queues included.                                    |
| `test_deleting_a_channel_deletes_all_its_connections`                      | Deleting a channel deletes its connections, listeners and queues too.                                                           |
| `test_ids_of_persisted_channels_are_returned`                              | The ids of persisted channels can be read alone.                                                                                |
| `test_connections_deleted_while_loading_their_channel_are_skipped`         | A connection whose listener or queue is missing doesn’t prevent loading its channel.                                            |
| `test_a_channel_with_incomplete_connections_can_be_deleted`                | Deleting a channel whose listeners or queues are partly missing, e.g. after an interrupted `persist`, deletes all<br/>the rest. |
| `test_a_channel_deleted_while_it_is_being_persisted_leaves_nothing_behind` | Simultaneous operations on a channel run one after the other.                                                                   |
| `test_deleting_a_channel_twice_does_not_fail`                              | Deleting is idempotent.                                                                                                         |
| `test_channels_whose_ids_share_a_prefix_do_not_mix`                        | Channels `a` and `ab` keep their own connections.                                                                               |
| `test_channel_ids_containing_the_key_separator_do_not_mix`                 | Channels `a` and `a:b` keep their own connections.                                                                              |

**Common causes**

* **A missing key raises the wrong error.** [`fetch_one()`](reference/persistence.md#eric_sse.repository.KvStorage.fetch_one) must raise
  [`ItemNotFound`](reference/exceptions.md#eric_sse.exception.ItemNotFound), not your database’s own error, e.g. a `KeyError`.
* **Deleting a missing key raises.** [`delete()`](reference/persistence.md#eric_sse.repository.KvStorage.delete) must do nothing instead.
* **A method is not async, or a search yields its results.** All the methods are awaited, so they must be `async def`, and
  [`fetch_by_prefix()`](reference/persistence.md#eric_sse.repository.KvStorage.fetch_by_prefix) must return a list: with `yield` it can’t be awaited.
* **Queues can’t be stored.** If your storage serialises values, e.g. with `pickle`, the default
  [`InMemoryQueue`](reference/entities.md#eric_sse.queues.InMemoryQueue) fails, as it can only live in memory. Give the builder a durable queue with
  `.queues(factory)`, that stores its messages itself, and test it with
  [`QueueContract`](reference/contracts.md#eric_sse.contracts.queue.QueueContract). See the `SqliteQueue` of [Persistence with a custom KvStorage](tutorial_kv_storage.md) for an example.
* **Listeners can’t be stored, or take too much space.** A listener that keeps live objects, such as its channel or a
  database client, must leave them out when it’s serialised, e.g. in `__getstate__`, and get them again on load. For
  the channel, use [`on_registered()`](reference/entities.md#eric_sse.listener.MessageQueueListener.on_registered), that is called on load too.

**What the tests can’t tell you**

They pass also if your storage blocks the event loop, or writes something after its call has been cancelled, which can happen
with async clients too. Check both yourself, see [Writing a queue or a storage](docs.md#writing-a-backend).

<a id="keep-it-in-your-suite"></a>

## 6. Keep it in your suite

Once everything passes, keep the test case in your suite: it checks your part against every new eric release.
You can add your own tests to the same class, they don’t affect the contract. Don’t redefine or skip contract tests:
a skipped test is not a passed one.

See [Verifying custom implementations](contracts.md) for the other contracts, e.g. for your own queues or channels.
