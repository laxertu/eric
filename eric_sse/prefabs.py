import asyncio
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor, Executor
from typing import Callable, AsyncIterable
from eric_sse import get_logger
from eric_sse.connection import ConnectionsFactory
from eric_sse.entities import AbstractChannel
from eric_sse.listener import MessageQueueListener
from eric_sse.message import SignedMessage, MessageContract, M, MIn, MOut
from eric_sse.exception import NoMessagesException, InvalidChannelException, InvalidConnectionException

logger = get_logger()


def _error_data(exception: Exception) -> dict:
    return {'error': type(exception).__name__, 'message': str(exception)}


class SSEChannel(AbstractChannel[MIn, MOut]):
    """
    SSE streaming channel.
    See `Mozilla docs <https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format>`_

    Messages are sent as SSE events, see :meth:`adapt`, and stream errors as events of type ``error``, see
    :meth:`adapt_error`.
    """

    def __init__(
            self,
            stream_delay_seconds: int = 0,
            retry_timeout_milliseconds: int = 5,
            channel_id: str | None = None,
            connections_factory: ConnectionsFactory | None = None
    ):
        super().__init__(
            stream_delay_seconds=stream_delay_seconds,
            channel_id=channel_id,
            connections_factory=connections_factory
        )
        self.retry_timeout_milliseconds = retry_timeout_milliseconds

    def to_dict(self) -> dict:
        return {**super().to_dict(), 'retry_timeout_milliseconds': self.retry_timeout_milliseconds}

    def adapt(self, msg: MOut) -> dict:
        """
        SSE adapter.

        Returns::

            {
                "event": "message type",
                "retry": "channel time out",
                "data": "original payload",
                "id": "message id"
            }

        "id" is optional, as in SSE specs: it's there only if the message has an :attr:`~eric_sse.message.MessageContract.id`.
        """
        event = {
            "event": msg.type,
            "retry": self.retry_timeout_milliseconds,
            "data": msg.payload
        }
        if msg.id is not None:
            event["id"] = msg.id
        return event

    def adapt_error(self, exception: Exception) -> dict:
        """
        SSE adapter for stream errors.

        Returns::

            {
                "event": "error",
                "retry": "channel time out",
                "data": {"error": "exception class name", "message": "exception message"}
            }
        """
        return {
            "event": "error",
            "retry": self.retry_timeout_milliseconds,
            "data": _error_data(exception)
        }


class DataProcessingListener(MessageQueueListener[M], ABC):
    """
    Listener for :meth:`DataProcessingChannel.process_queue`: implement :meth:`process`.

    With a ``ProcessPoolExecutor`` it is pickled for every message, so it must not keep its channel or anything else that
    can't be pickled, and changes made to it by :meth:`process` stay in the worker process.
    """

    @abstractmethod
    def process(self, msg: M) -> None:
        """
        Processes a message. It is a plain method, as it runs in a thread or a process of the executor: it can block,
        and with threads it must be thread-safe.

        Only :meth:`DataProcessingChannel.process_queue` calls it. Other ways to consume messages, such as
        :meth:`~eric_sse.entities.AbstractChannel.message_stream`, call :meth:`on_message`.
        """
        ...

    def processor(self) -> Callable[[M], None]:
        return self.process


class DataProcessingChannel(AbstractChannel[MIn, MOut]):
    """
    Channel intended for concurrent processing of data, by listeners that extend :class:`DataProcessingListener`.

    Relies on `concurrent.futures.Executor <https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.Executor>`_.
    Just override **adapt** method to control output returned to clients
    """

    def __init__(
            self,
            max_workers: int,
            stream_delay_seconds: int = 0,
            executor_class: Executor.__class__ = ThreadPoolExecutor,
            channel_id: str | None = None,
            connections_factory: ConnectionsFactory | None = None
    ):
        """
        :param max_workers: Num of workers to use
        :param stream_delay_seconds: Can be used to limit response rate of streaming. Only applies to message_stream calls.
        :param executor_class: The constructor of some Executor class. Defaults to  `ThreadPoolExecutor  <https://docs.python.org/3/library/concurrent.futures.html#concurrent.futures.ThreadPoolExecutor>`_.
        :param channel_id: Optionally sets the channel id.
        :param connections_factory: See :class:`~eric_sse.entities.AbstractChannel`.
        """
        super().__init__(stream_delay_seconds=stream_delay_seconds, channel_id=channel_id, connections_factory=connections_factory)
        self.max_workers = max_workers
        self.executor_class = executor_class

    def to_dict(self) -> dict:
        """**executor_class** is stored as a class object: the storage engine must be able to serialise it."""
        return {**super().to_dict(), 'max_workers': self.max_workers, 'executor_class': self.executor_class}

    async def process_queue(self, connection_id: str) -> AsyncIterable[dict]:
        """
        Processes the messages in the queue of a given connection: runs its listener's
        :meth:`~DataProcessingListener.process` concurrently in the executor, and yields each message, adapted, as soon as it's processed. See **adapt** method.

        A result can also wait for the message being taken from the queue at that moment, i.e. for a call to its backend.

        It ends when it finds the queue empty. At most **max_workers** messages are taken from the queue at a time, so the
        others are still there if the caller stops earlier. Those being processed go on, and their errors reach error
        handlers, unless the event loop shuts down meanwhile: then their errors are lost.

        Raises a TypeError, leaving messages in the queue, if the listener is not a :class:`DataProcessingListener`.

        Errors are handled as by :meth:`~eric_sse.entities.AbstractChannel.wait_next`, in the channel's process:
        listener errors are logged and passed to error handlers, and the message is yielded anyway. Queue errors and a
        :class:`~eric_sse.exception.StoppedListenerException`, also when the listener is stopped meanwhile, are re-raised
        after the messages already popped are yielded, so they are not lost.

        It belongs to the connection registered when it starts. If that one is removed or replaced meanwhile, see
        :meth:`~eric_sse.entities.AbstractChannel.register_connection`, it takes no more messages, and raises an
        :class:`~eric_sse.exception.InvalidConnectionException` in the same way.
        """
        connection = self.get_connection(connection_id)
        process = connection.listener.processor()
        loop = asyncio.get_running_loop()
        executor = self.executor_class(max_workers=self.max_workers)
        processing: set[asyncio.Task[MOut]] = set()
        pop_error: Exception | None = None
        go_on = True
        try:
            while True:
                while go_on and len(processing) < self.max_workers:
                    try:
                        self._check_registered(connection)
                        msg = await self._pop_next(connection_id)
                    except NoMessagesException:
                        go_on = False
                    except Exception as e:
                        pop_error = e
                        go_on = False
                    else:
                        # Handed over before anything can cancel this generator, or the message would be lost
                        handed_over = self.__hand_over(executor, process, msg)
                        processing.add(loop.create_task(self.__processed(handed_over, connection_id, msg)))
                if not processing:
                    break
                done, processing = await asyncio.wait(processing, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    yield self.adapt(task.result())
        finally:
            executor.shutdown(wait=False)  # Waiting would block the event loop

        if pop_error is not None:
            raise pop_error

    @staticmethod
    def __hand_over(executor: Executor, process: Callable[[MOut], None], msg: MOut) -> asyncio.Future[None]:
        loop = asyncio.get_running_loop()
        try:
            return loop.run_in_executor(executor, process, msg)
        except Exception as e:  # E.g. a broken process pool: an error as those of the listener
            refused = loop.create_future()
            refused.set_exception(e)
            return refused

    async def __processed(self, handed_over: asyncio.Future[None], connection_id: str, msg: MOut) -> MOut:
        try:
            await handed_over
        except Exception as e:
            await self._on_listener_error(connection_id, msg, e)
        return msg

    def adapt(self, msg: MOut) -> dict:
        """

        Returns a dictionary in the following format::

            {
                "event": message type
                "data": message payload
            }
        """

        return {
            "event": msg.type,
            "data": msg.payload
        }

    def adapt_error(self, exception: Exception) -> dict:
        """
        Returns a dictionary in the following format::

            {
                "event": "error",
                "data": {"error": "exception class name", "message": "exception message"}
            }
        """
        return {
            "event": "error",
            "data": _error_data(exception)
        }

class SimpleDistributedApplicationListener(MessageQueueListener[SignedMessage]):
    """
    Listener for distributed applications.

    It dispatches through the channel it is registered to, see :meth:`on_registered`: any channel, including
    when listeners are created or loaded from persistence.

    It can be pickled if its actions can: use functions defined in a module, not lambdas or nested functions.
    """

    def __init__(self):
        super().__init__()
        self.__registration: tuple[AbstractChannel[SignedMessage, SignedMessage], str] | None = None
        self.__actions: dict[str, Callable[[SignedMessage], list[MessageContract]]] = dict()
        self.__internal_actions: dict[str, Callable[[], None]] = {
            'start': self.start,
            'stop': self.stop
        }

    def __getstate__(self) -> dict:
        # Without its channel, that would bring all its connections: on_registered() sets it again on load
        return {**self.__dict__, '_SimpleDistributedApplicationListener__registration': None}

    def on_registered(self, channel: AbstractChannel[SignedMessage, SignedMessage], connection_id: str) -> None:
        """Keeps **channel**, to dispatch messages through it, and **connection_id**, to sign them."""
        self.__registration = (channel, connection_id)

    def set_action(self, name: str, action: Callable[[SignedMessage], list[MessageContract]]):
        """
        Hooks a callable to a string key.

        Callables are selected when listener processes the message depending on its type.

        They should return a list of MessageContract instances corresponding to response to action requested.

        Reserved actions are 'start', 'stop'.
        Receiving a message with one of these types will fire corresponding action.

        """
        if name in self.__internal_actions:
            raise KeyError(f'Trying to set an internal action {name}')
        self.__actions[name] = action

    async def dispatch_to(self, receiver_id: str, msg: MessageContract):
        """Dispatches **msg** to connection **receiver_id**, signed with this listener's connection id."""
        if self.__registration is None:
            raise InvalidChannelException('Listener has no channel: register it to a channel')
        channel, connection_id = self.__registration
        await channel.dispatch(
            receiver_id,
            SignedMessage(sender_id=connection_id, msg_type=msg.type, msg_payload=msg.payload, msg_id=msg.id)
        )

    async def on_message(self, msg: SignedMessage) -> None:
        """
        Executes action corresponding to message's type, and dispatches its responses to the sender. Messages without
        an action are ignored.

        All the responses go to the same connection: if the sender's one is removed or replaced meanwhile, see
        :meth:`~eric_sse.entities.AbstractChannel.register_connection`, the remaining ones are not sent, and an
        :class:`~eric_sse.exception.InvalidConnectionException` is raised.

        Actions are plain functions that run on the event loop, so they must not wait for anything slow.

        Errors are not handled here: the channel passes them to its listener error handlers.
        """
        internal_action = self.__internal_actions.get(msg.type)
        if internal_action is not None:
            internal_action()
            return

        action = self.__actions.get(msg.type)
        if action is None:
            logger.debug(f'Unknown action {msg.type}')
            return

        check_sender: Callable[[], None] | None = None
        for response in action(msg):
            if check_sender is None:
                check_sender = self.__sender_check(msg.sender_id)
            check_sender()  # Nothing can be awaited between this and dispatch_to(), that looks the sender up by id
            await self.dispatch_to(msg.sender_id, response)

    def __sender_check(self, sender_id: str) -> Callable[[], None]:
        """Returns a function that raises if the connection that **sender_id** has now is not registered any more."""
        if self.__registration is not None:
            channel, _ = self.__registration
            try:
                sender = channel.get_connection(sender_id)
            except InvalidConnectionException:
                pass
            else:
                return lambda: channel._check_registered(sender)
        return lambda: None  # Without channel or sender dispatch_to() decides: subclasses may reach it in another way

class SimpleDistributedApplicationChannel(SSEChannel[SignedMessage, SignedMessage]):

    """
    Channel for :class:`~eric_sse.prefabs.SimpleDistributedApplicationListener` instances.

    Use a connections factory or repository that creates them, e.g.
    ``ChannelRepositoryBuilder(SimpleDistributedApplicationChannel).listeners(SimpleDistributedApplicationListener)``.
    """
