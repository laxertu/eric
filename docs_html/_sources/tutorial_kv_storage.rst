Persistence with a custom KvStorage
===================================

The building blocks of :doc:`tutorial_in_memory`, persisted with SQLite from the standard library, so channels,
listeners and pending messages survive an application restart.

The persistence layer needs two pieces from you:

* A :class:`~eric_sse.repository.KvStorage`: a key-value store with prefix search. The library stores everything it
  persists through it. Values are stored as they are, so serialisation (here ``pickle``) is up to the storage.
* A durable :class:`~eric_sse.queues.Queue`, if messages must survive a restart. Messages are not saved by the
  storage: a queue writes them itself on every push and pop. When the storage serialises a queue, only its
  identity should be saved. :class:`~eric_sse.queues.InMemoryQueue` can't be serialised at all, so it only works
  with storages that keep objects in process.

.. warning::

    Loading a pickle can run any code. Whoever can write to the database can run code in your application, so use
    ``pickle`` only if nobody else can write to it: restrict its access, and don't share it with less trusted
    applications. Otherwise serialise with a format that only holds data, such as JSON, converting your objects yourself.

:class:`~eric_sse.builder.ChannelRepositoryBuilder` wires the rest. It gives channels, connections, listeners and
queues their own key prefix in one storage, and returns a channel repository.

Persistence is always explicit: :meth:`~eric_sse.repository.ChannelRepository.create` only builds a channel, and
:meth:`~eric_sse.repository.ChannelRepository.persist` stores it with its connections.
:meth:`~eric_sse.entities.AbstractChannel.dispatch` and :meth:`~eric_sse.entities.AbstractChannel.broadcast` never
need a ``persist()``.

A queue only has to implement :meth:`~eric_sse.queues.Queue.push` and :meth:`~eric_sse.queues.Queue.pop`, and both are
async. ``sqlite3`` blocks while it works, so here every query runs in a thread. When a client leaves, its pop is cancelled
but the thread goes on: :func:`~eric_sse.cancellation.finish` waits for it, and a message it has already taken goes back to
its place. With an async client you wouldn't need threads, but you would have to check what it does when a call is
cancelled. :ref:`writing-a-backend` explains the rules.

.. literalinclude:: ../../examples/tutorial_kv_storage.py
    :language: python

Output::

    First run: persisted channel 0801e78c-2985-44fd-92f3-6d0a0a20a3d3 and dispatched 2 messages
    Second run: loaded channel with retry timeout 1000 ms
      greeting: hello
      greeting: are you still there?
