from typing import Any, Generic, TYPE_CHECKING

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

    Optionally you can override on_message method if you need to inject code at message delivery time.
    """

    def __init__(self):
        self.__is_running: bool = False

    def on_registered(self, channel: 'AbstractChannel[Any, M]', connection_id: str) -> None:
        """
        Hook called when the listener is registered to **channel**, through connection **connection_id**, see
        :meth:`~eric_sse.entities.AbstractChannel.register_connection`. Also called when a channel is loaded from
        persistence. Does nothing by default: override it if the listener needs its channel or its address, e.g. to
        dispatch messages.

        If your storage serialises listeners, leave **channel** out of what is serialised, e.g. in ``__getstate__``: it
        would include all its connections, and this hook is called again on load.
        """
        pass

    def on_message(self, msg: M) -> None:
        """Event handler. It executes when a message is delivered to client"""
        pass

    def start(self) -> None:
        self.__is_running = True

    def stop(self) -> None:
        self.__is_running = False

    def is_running(self) -> bool:
        return self.__is_running

