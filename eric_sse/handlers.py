from eric_sse.message import MessageContract


class QueuingErrorHandler:
    """
    Handles errors raised by queues, see :meth:`~eric_sse.entities.AbstractChannel.add_queuing_error_handler`.

    Methods do nothing by default: override the ones you need. The channel awaits them, so the operation that failed
    lasts until they finish.
    """

    async def handle_push_error(self, connection_id: str, msg: MessageContract, exception: Exception) -> None:
        """Called when pushing **msg** to the queue of connection **connection_id** fails. The exception is re-raised afterwards."""
        pass

    async def handle_pop_error(self, connection_id: str, exception: Exception) -> None:
        """Called when popping from the queue of connection **connection_id** fails. The exception is re-raised afterwards."""
        pass


class ListenerErrorHandler:
    """
    Handles errors raised by listeners, see :meth:`~eric_sse.entities.AbstractChannel.add_listener_error_handler`.

    Methods do nothing by default: override the ones you need. The channel awaits them, so the operation that failed
    lasts until they finish.
    """

    async def handle_on_message_error(self, connection_id: str, msg: MessageContract, exception: Exception) -> None:
        """
        Called when :meth:`~eric_sse.listener.MessageQueueListener.on_message` of connection **connection_id** fails,
        or :meth:`~eric_sse.prefabs.DataProcessingListener.process` if it runs in a
        :class:`~eric_sse.prefabs.DataProcessingChannel`. The exception is not re-raised: **msg** is delivered anyway.
        """
        pass
