Error handling
==============

Errors raised by queues and listeners are passed to error handlers registered on the channel.
Then the channel either re-raises them or, where it swallows them (e.g. a listener's ``on_message``, or a push during a broadcast), logs them.

A handler that fails is logged too, and affects neither delivery nor the other handlers.

Their methods are async and the channel awaits them, so the operation that failed ends after them: don't block the event
loop, and keep them short.

Handlers are not persisted: register them on each channel, or once on a
:class:`~eric_sse.builder.ChannelRepositoryBuilder`, that registers them on every channel it creates or loads.

.. code-block:: python

    from eric_sse.handlers import ListenerErrorHandler

    class AlertOnFailure(ListenerErrorHandler):
        async def handle_on_message_error(self, connection_id, msg, exception):
            await send_alert(f'{connection_id} failed on {msg.type}: {exception!r}')

    channel.add_listener_error_handler(AlertOnFailure())

:class:`~eric_sse.prefabs.DataProcessingChannel` handles errors the same way when
:meth:`~eric_sse.prefabs.DataProcessingListener.process` runs in an executor: its errors are handled in the channel's
process, and queue errors are re-raised after the messages already popped are processed.

A cancellation is not an error: if a client leaves while ``on_message`` is running, handlers are not called.

Subclasses that notify listeners their own way get the same behaviour by popping with
:meth:`~eric_sse.entities.AbstractChannel._pop_next` and passing listener errors to
:meth:`~eric_sse.entities.AbstractChannel._on_listener_error`. Await both. If they consume a connection for a while, they
should call :meth:`~eric_sse.entities.AbstractChannel._check_registered` before each pop, to end when it's replaced.

See :doc:`dead_letter` for a handler that implements a common pattern.

Stream errors
=============

Once started, :meth:`~eric_sse.entities.AbstractChannel.message_stream` doesn't raise: it yields errors to the client, formatted by
:meth:`~eric_sse.entities.AbstractChannel.adapt_error`, as messages are formatted by
:meth:`~eric_sse.entities.AbstractChannel.adapt`.

* An :class:`~eric_sse.exception.InvalidConnectionException`, an :class:`~eric_sse.exception.InvalidChannelException`
  or a :class:`~eric_sse.exception.StoppedListenerException` is yielded as it is, and the stream ends. The first one means
  that the connection has been removed, or replaced by another one with the same id. A listener stopped while the stream
  waits ends it with no error: the stream notices it after the wait.
* Any other error is logged and yielded as an :class:`~eric_sse.exception.InternalStreamError`, so that its details,
  e.g. a backend address, don't reach clients. :meth:`~eric_sse.entities.AbstractChannel.on_error` decides whether the
  stream goes on, after a pause of :attr:`~eric_sse.entities.AbstractChannel.wait_timeout_seconds`.

:class:`~eric_sse.prefabs.SSEChannel` sends them as SSE events of type ``error``::

    {
        "event": "error",
        "retry": 5,
        "data": {"error": "InternalStreamError", "message": "Internal error"}
    }

Channels extending :class:`~eric_sse.entities.AbstractChannel` directly must implement ``adapt_error``; override it in
prefab subclasses to change the format.

Timeouts are not errors: an idle stream waits :attr:`~eric_sse.entities.AbstractChannel.wait_timeout_seconds` for a
message, then checks whether its listener is still running. Each time, the wait ends with a
:class:`~eric_sse.exception.NoMessagesException`, nothing is yielded, and the
:meth:`~eric_sse.entities.AbstractChannel.on_wait_timeout` hook is called, e.g. to collect metrics or to end idle streams.

See :doc:`reference/handlers` for the classes.
