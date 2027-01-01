Guide
=====

Eric is a toolkit for async messaging: **channels** deliver **messages** to their subscribers, called
**connections**, and stream them to clients in the channel's output format. The format of the prefabs is the one of
Server Sent Events, so a web server can return a channel's stream as it is.

Everything works in memory out of the box. Persistence, durable queues, error handling and custom channels are
optional parts you add when you need them.

Coming from version 3? See :doc:`upgrading_4`.

A first example
---------------

The following code creates a channel, subscribes to it, sends a message and streams it.
`Here <https://github.com/laxertu/eric/blob/master/examples/inmemory.py>`_ is the complete example.

.. code-block:: python

    import asyncio

    from eric_sse.message import Message
    from eric_sse.prefabs import SSEChannel

    channel = SSEChannel()
    connection = channel.add_connection()

    async def main():
        await channel.dispatch(connection.id, Message(msg_type='welcome', msg_payload='Hello!'))

        async for sse_event in channel.message_stream(connection.id):
            print(f'Received message: {sse_event}')

    if __name__ == '__main__':
        asyncio.run(main())

The model
---------

* A **message** (:class:`~eric_sse.message.MessageContract`) has a type, a payload and an optional id.
  :class:`~eric_sse.message.Message` is the plain one, :class:`~eric_sse.message.SignedMessage` adds a sender.
* A **channel** (:class:`~eric_sse.entities.AbstractChannel`) is where messages are sent: to one connection with
  :meth:`~eric_sse.entities.AbstractChannel.dispatch`, or to all of them with
  :meth:`~eric_sse.entities.AbstractChannel.broadcast`. It decides the output format through
  :meth:`~eric_sse.entities.AbstractChannel.adapt`.
* A **connection** (:class:`~eric_sse.connection.Connection`) is a subscription to a channel: a listener and its own
  queue, with an id. :meth:`~eric_sse.entities.AbstractChannel.add_connection` creates one,
  :meth:`~eric_sse.entities.AbstractChannel.register_listener` creates one around your listener.
* A **listener** (:class:`~eric_sse.listener.MessageQueueListener`) is what the subscriber does with each message, in
  :meth:`~eric_sse.listener.MessageQueueListener.on_message`. It does nothing by default.
* A **queue** (:class:`~eric_sse.queues.Queue`) is where a connection's messages wait until they are consumed.
  :class:`~eric_sse.queues.InMemoryQueue` is the default.

How a message travels
---------------------

::

    dispatch / broadcast ──> before_dispatch hook ──> connection's queue
                                                            │
                     client <── adapt <── on_message <── consumer

1. ``dispatch`` or ``broadcast`` passes the message to the
   :meth:`~eric_sse.entities.AbstractChannel.before_dispatch` hook, that can change it or drop it, then pushes it to
   the queue of each recipient connection. Sending never waits for consumers.
2. A consumer pops the message from the queue, the connection's listener receives it in ``on_message``, and the
   channel adapts it to its output format.

There are three ways to consume a connection's messages:

* :meth:`~eric_sse.entities.AbstractChannel.message_stream`: an async stream, what a web server returns to a client.
  It starts the listener, waits for messages without consuming CPU, and ends when the listener is stopped.
* :meth:`~eric_sse.entities.AbstractChannel.wait_next`: one message at a time, for code that pulls messages itself.
  ``await channel.wait_next(connection_id, 5)`` waits up to 5 seconds. With 0 it takes a message already queued, or raises a
  :class:`~eric_sse.exception.NoMessagesException` at once. It requires a started listener.
* :meth:`~eric_sse.prefabs.DataProcessingChannel.process_queue`: processes the queued messages in parallel, in an executor,
  and ends when the queue is empty. It's for heavy work: the listener must be a
  :class:`~eric_sse.prefabs.DataProcessingListener`, whose plain :meth:`~eric_sse.prefabs.DataProcessingListener.process`
  is called instead of ``on_message``. It requires a started listener too.

When a client leaves or comes back
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

* **A client leaves**: the web server cancels its stream. A message waiting in the queue stays there, but the one that
  ``on_message`` is handling at that moment is lost, unless the queue is a :doc:`ReliableQueue <reliable_queue>`.
* **A connection is replaced**: a stream belongs to the connection it started with, and so does a ``process_queue``. If
  :meth:`~eric_sse.entities.AbstractChannel.register_connection` puts another connection with the same id in its place, they
  end with an :class:`~eric_sse.exception.InvalidConnectionException`, as if the connection had been removed. If both
  connections use the same queue, a stream that was already waiting may still take one message of the new client.

What to await
-------------

**If you await it, it may wait for a backend. If it is a plain method, it never does.**

You don't need to know which queue or storage is behind a channel: the code is the same in memory and with a remote
backend, and waiting never blocks the event loop.

* **Await** everything that sends, delivers, stores or loads: ``dispatch``, ``broadcast``, ``wait_next``, and all the methods
  of queues, storages and repositories except ``create``.
* **Call** the rest: ``add_connection``, ``remove_connection``, a listener's ``start`` and ``stop``, a repository's ``create``.

What you write follows the same rule. ``on_message`` and error handlers are ``async def``: they can await anything, e.g. send
another message. Channel hooks, such as ``before_dispatch``, are plain methods that run on the event loop, so they must not
wait for anything.

Channels belong to one event loop. From another thread, hand the call over to that loop:

.. code-block:: python

    # loop is the one where the channel is used: asyncio.get_running_loop(), called there
    future = asyncio.run_coroutine_threadsafe(channel.dispatch(connection_id, message), loop)
    future.result(timeout=5)  # Optional: waits until it's sent, and raises its errors. Never call it in the loop's own thread

Prefabs
-------

* :class:`~eric_sse.prefabs.SSEChannel`: Server Sent Events output, the general purpose channel.
* :class:`~eric_sse.prefabs.DataProcessingChannel`: processes queued messages in parallel and streams the results to
  the client that pushed them.
* :class:`~eric_sse.prefabs.SimpleDistributedApplicationChannel`: a mediator between listeners that communicate with
  each other through actions.
* :class:`~eric_sse.servers.SocketServer` and :class:`~eric_sse.clients.SocketClient`: drive channels from other
  processes through a Unix socket.

Making it yours
---------------

Each part has its own extension point, so you only replace what you need:

.. list-table::
   :header-rows: 1

   * - To change
     - Do this
   * - What happens when a message arrives
     - Subclass :class:`~eric_sse.listener.MessageQueueListener` and override :meth:`~eric_sse.listener.MessageQueueListener.on_message`
   * - How messages are processed in parallel
     - Subclass :class:`~eric_sse.prefabs.DataProcessingListener` and implement :meth:`~eric_sse.prefabs.DataProcessingListener.process`
   * - The output format
     - Override :meth:`~eric_sse.entities.AbstractChannel.adapt` and
       :meth:`~eric_sse.entities.AbstractChannel.adapt_error`, or extend
       :class:`~eric_sse.entities.AbstractChannel`
   * - Channel behaviour: subscriptions, streams, filtering, errors
     - Override the channel's hooks, e.g. :meth:`~eric_sse.entities.AbstractChannel.on_connection_added`,
       :meth:`~eric_sse.entities.AbstractChannel.on_stream_end`, :meth:`~eric_sse.entities.AbstractChannel.before_dispatch`,
       :meth:`~eric_sse.entities.AbstractChannel.on_error`. They do nothing by default
   * - Where messages wait, e.g. a durable backend
     - Implement a :class:`~eric_sse.queues.Queue`: ``push`` and ``pop(timeout)``, see :ref:`writing-a-backend`
   * - Where channels and connections are stored
     - Implement a :class:`~eric_sse.repository.KvStorage` and give it to a
       :class:`~eric_sse.builder.ChannelRepositoryBuilder`, see :doc:`persistence` and :ref:`writing-a-backend`
   * - What happens when a queue or a listener fails
     - Register error handlers, see :doc:`error_handling`, or use the :doc:`dead_letter` and :doc:`reliable_queue`
       patterns

Persistence is always explicit: channels and their connections are stored when you call :meth:`~eric_sse.repository.ChannelRepository.persist` on a repository,
never implicitly. Messages are stored by queues themselves, so sending never needs a ``persist``.

When you write your own storage, queue or channel, check it with the test suites in :doc:`contracts`. :doc:`howto_repository`
shows how, step by step.

.. _writing-a-backend:

Writing a queue or a storage
----------------------------

All their methods are ``async def``:

.. list-table::
   :header-rows: 1

   * - Class
     - Required
     - Optional, to make fewer calls
   * - :class:`~eric_sse.queues.Queue`
     - ``push``, ``pop(timeout)``
     - ``push_to_many``, used by broadcasts
   * - :class:`~eric_sse.repository.KvStorage`
     - ``fetch_one``, ``fetch_by_prefix``, ``upsert``, ``delete``
     - ``fetch_many``, ``upsert_many``, ``delete_many``, used to load, persist and delete the connections of a channel

Start with the required ones. By default, the optional ones call them once per item.

Two rules apply to every method:

1. **Don't block the event loop.** Use an async client, or run a blocking one in threads.
2. **Change nothing after a cancellation.** When a client leaves, its task is cancelled, and with it the call to your
   backend. Once the call has ended, it must write nothing more, and a message that ``pop`` has already taken must go
   back to the queue.

With an async client, check what it does when a call is cancelled: it must wait for the answer, or really cancel the
request. If it only stops waiting, a request already sent may be applied after the call has ended and, for example, bring
back a deleted channel. Threads have the same problem, as they go on after a cancellation.

:func:`~eric_sse.cancellation.finish` waits for the work to end before letting the cancellation through. It works with
threads, as here, and with coroutines:

.. code-block:: python

    import asyncio

    from eric_sse.cancellation import finish
    from eric_sse.exception import NoMessagesException
    from eric_sse.queues import Queue


    def in_thread(function, *args):
        return asyncio.get_running_loop().run_in_executor(None, function, *args)


    class MyQueue(Queue):
        def __init__(self, client):
            self.client = client  # Its methods block

        async def push(self, message):
            await finish(lambda: in_thread(self.client.put, message))

        async def pop(self, timeout=0):
            deadline = asyncio.get_running_loop().time() + timeout
            while True:
                # undo is called only after a cancellation, with what take() returned
                message = await finish(lambda: in_thread(self.client.take), undo=self.give_back)
                if message is not None:
                    return message
                if asyncio.get_running_loop().time() >= deadline:
                    raise NoMessagesException
                await asyncio.sleep(0.05)

        def give_back(self, message):
            return in_thread(self._put_back, message)

        def _put_back(self, message):
            if message is not None:
                self.client.put_first(message)

With threads, return the future of ``run_in_executor``, as above. With a coroutine, such as ``asyncio.to_thread`` or a call
to an async client, the work may run twice when the application shuts down, so it must tolerate it. Don't wait for messages
inside ``finish``, and give timeouts to remote calls, because a cancelled task doesn't end until ``finish`` does.
:doc:`tutorial_kv_storage` has a complete queue and storage.

Where to go next
----------------

* :doc:`tutorials`: two complete programs, in memory and persisted with SQLite.
* :doc:`persistence`, :doc:`error_handling`, :doc:`dead_letter`, :doc:`reliable_queue` and :doc:`contracts`: one
  topic each.
* :doc:`class_reference`: every class, generated from the source code.
* :doc:`upgrading_4`: what to change in code written for version 3.


.. toctree::
   :maxdepth: 2
   :hidden:

   persistence
   error_handling
   queuing_patterns
   contracts
   howto_repository
