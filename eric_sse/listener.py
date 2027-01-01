from typing import Any, Callable, Generic, TYPE_CHECKING

import eric_sse
from eric_sse.message import M

if TYPE_CHECKING:
    from eric_sse.entities import AbstractChannel


logger = eric_sse.get_logger()

class MessageQueueListener(Generic[M]):
    """
    Base class for listeners.

    Generic on the type of messages it handles, e.g. ``MessageQueueListener[SignedMessage]``. Plain
    ``MessageQueueListener`` handles any message.

    Optionally you can override :meth:`on_message` if you need to inject code at message delivery time.
    To process messages in parallel, see :class:`~eric_sse.prefabs.DataProcessingListener`.
    """

    def __init__(self):
        self.__is_running: bool = False

    def on_registered(self, channel: 'AbstractChannel[Any, M]', connection_id: str) -> None:
        """
        Hook called when the listener is registered to **channel**, through connection **connection_id**, see
        :meth:`~eric_sse.entities.AbstractChannel.register_connection`. Also called when a channel is loaded from
        persistence. Does nothing by default: override it if the listener needs its channel or its address, e.g. to
        dispatch messages.
        """
        pass

    async def on_message(self, msg: M) -> None:
        """
        Event handler. The channel awaits it when a message is delivered, before returning the message to the client.

        It runs on the event loop: await what takes time, and run blocking code in a thread, e.g. with
        ``asyncio.to_thread``. Meanwhile other connections go on, while the next messages of this one wait.
        """
        pass

    def processor(self) -> Callable[[M], None]:
        """
        Function :meth:`~eric_sse.prefabs.DataProcessingChannel.process_queue` runs in its executor for every message.

        Raises a TypeError by default, as only a :class:`~eric_sse.prefabs.DataProcessingListener` can process messages.
        A listener that wraps another one should delegate it, as :class:`~eric_sse.profiling.ProfiledListener` does.
        """
        raise TypeError(
            f'{type(self).__name__} can not process messages: extend DataProcessingListener and implement process()'
        )

    def start(self) -> None:
        self.__is_running = True

    def stop(self) -> None:
        self.__is_running = False

    def is_running(self) -> bool:
        return self.__is_running

