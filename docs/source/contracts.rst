Verifying custom implementations
================================

Contracts are abstract test suites, shipped with the library, that describe what every implementation of a part has
to do. If you write your own part, e.g. a :class:`~eric_sse.repository.KvStorage` for your database, a contract tells
you whether it behaves as the library expects.

**An implementation is valid if all the tests of its contract pass.**

Available contracts
-------------------

Mix each contract with ``unittest.IsolatedAsyncioTestCase``, as their tests are async. A plain ``TestCase`` would report
them as passed without running them, so defining such a class raises a ``TypeError``.

.. list-table::
   :header-rows: 1

   * - Contract
     - Verifies
   * - :class:`~eric_sse.contracts.repository.ChannelRepositoryContract`
     - Channel repositories, whatever their storages, listeners, queues or custom repositories. Also that a channel deleted
       while it's being persisted, or whose connections are incomplete, leaves nothing behind
   * - :class:`~eric_sse.contracts.channel.ChannelContract`
     - Channel classes: managing connections and delivering messages. Also that a stream ends when its connection is removed
       or replaced, and takes nothing from the new one if it has a different queue
   * - :class:`~eric_sse.contracts.error_handling.ChannelErrorHandlingContract`
     - Channel classes, when queues and listeners fail
   * - :class:`~eric_sse.contracts.queue.QueueContract`
     - :class:`~eric_sse.queues.Queue` implementations. Also that waiting doesn't block the event loop, that a cancelled wait
       takes no message sent after it, and that ``push_to_many`` and broadcasts keep the order
   * - :class:`~eric_sse.contracts.reliable_queue.ReliableQueueContract`
     - :class:`~eric_sse.queue_patterns.ReliableQueue` setups, whatever their inner queue and in-flight storage

:mod:`eric_sse.contracts.doubles` holds the failing parts and recording error handlers the contracts use. You can
reuse them in your own tests.

How to verify an implementation
-------------------------------

For a step by step guide, with the repository contract as example, see :doc:`howto_repository`.

Every contract takes a :class:`~eric_sse.builder.ChannelRepositoryBuilder` as fixture, so you only need to write a
builder configured with your parts:

1. Subclass the contract together with ``IsolatedAsyncioTestCase``.
2. Implement ``create_builder()``, returning a builder that uses your parts. It is called once per test.
   ``ReliableQueueContract.create_builder`` also receives the visibility timeout to give your reliable queues.
3. Implement ``channel_data()``, returning the data passed to the repository's ``create`` for the builder's channel
   class, without ``channel_id``.
4. Run it with your test runner, e.g. ``pytest test_my_storage.py``.

.. code-block:: python

    from unittest import IsolatedAsyncioTestCase

    from eric_sse.builder import ChannelRepositoryBuilder
    from eric_sse.contracts.repository import ChannelRepositoryContract
    from eric_sse.prefabs import SSEChannel

    from my_package import RedisQueue, RedisStorage


    class RedisStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
        def create_builder(self) -> ChannelRepositoryBuilder:
            return ChannelRepositoryBuilder(SSEChannel, RedisStorage()).queues(RedisQueue)

        def channel_data(self) -> dict:
            return {'retry_timeout_milliseconds': 10}

Contracts are not ``TestCase`` themselves, so test runners do not collect the abstract suite.

Rules
-----

* **Start every test from empty storages.** Some tests check that a repository returns exactly what was persisted.
  With an external storage, either clean it in ``setUp`` / ``tearDown``, or their async
  versions ``asyncSetUp`` / ``asyncTearDown``, or have ``create_builder()`` return a builder
  over a new namespace (e.g. a random key prefix) each time.
* **With a storage that serialises values, use queues it can serialise.** Queues are persisted with their connections,
  so if your storage uses e.g. ``pickle``, queues must be picklable. The default :class:`~eric_sse.queues.InMemoryQueue`
  isn't: give the builder another one with :meth:`~eric_sse.builder.ChannelRepositoryBuilder.queues`. See the common
  causes of failures in :doc:`howto_repository`.
* **Do not redefine or skip contract tests.** A skipped or redefined test is not a passed one, so the implementation
  cannot be considered valid.
* You can add your own tests to the same class: they do not affect the contract.

See :doc:`reference/contracts` for the contract classes.
