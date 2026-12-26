import asyncio
import threading
from abc import ABC, abstractmethod
from queue import SimpleQueue, Empty, Full
from typing import Generic

from eric_sse import get_logger
from eric_sse.message import M, MIn, MOut
from eric_sse.exception import NoMessagesException, RepositoryError

logger = get_logger()


class Queue(ABC, Generic[MIn, MOut]):
    """
    Abstract base class for queues (FIFO).

    Generic on the type of messages pushed (**MIn**) and popped (**MOut**), e.g. ``Queue[SignedMessage, SignedMessage]``.
    They differ when a queue transforms messages, as :class:`~eric_sse.queue_patterns.ReliableQueue` does.
    Plain ``Queue`` holds any message.

    Implementations must provide :meth:`pop` and :meth:`push`. Override :meth:`wait_pop` too if the backend
    can wait for messages without blocking a thread, as :class:`~eric_sse.queues.InMemoryQueue` does.
    """

    @abstractmethod
    def pop(self, timeout: float = 0) -> MOut:
        """
        Next message from the queue.

        :param timeout: Seconds to wait for a message. With 0 it returns immediately.

        Raises a :class:`~eric_sse.exception.NoMessagesException` if no message is available, after waiting
        **timeout** seconds.
        """
        ...

    @abstractmethod
    def push(self, message: MIn) -> None:
        ...

    async def wait_pop(self, timeout: float) -> MOut:
        """
        Waits for the next message without blocking the event loop.

        The default implementation runs :meth:`pop` with **timeout** in a worker thread, so it takes one thread
        per waiting call. Override it with a native async wait when possible.

        Cancelling it doesn't stop that thread, that keeps waiting until **timeout**. If it gets a message, it puts it
        back with :meth:`push`, so at the end of the queue. Override this method if :meth:`push` doesn't accept what
        :meth:`pop` returns.

        :param timeout: Seconds to wait for a message.

        Raises a :class:`~eric_sse.exception.NoMessagesException` if no message arrives within **timeout**.
        """
        lock = threading.Lock()  # Either the caller or the queue gets the message, whenever the cancellation comes
        popped: list[MOut] = []
        cancelled = False

        def pop() -> MOut:
            message = self.pop(timeout)
            with lock:
                if not cancelled:
                    popped.append(message)
                    return message
            # Done by this thread, as the event loop may be closing
            self.__put_back(message)
            raise NoMessagesException

        try:
            return await asyncio.to_thread(pop)
        except asyncio.CancelledError:
            with lock:
                cancelled = True
            for message in popped:
                self.__put_back(message)
            raise

    def __put_back(self, message: MOut) -> None:
        try:
            self.push(message)
        except Exception as e:
            logger.error(f'Message lost after a cancelled wait: {e!r}')


def _resolve(waiter: asyncio.Future) -> None:
    if not waiter.done():
        waiter.set_result(None)


class InMemoryQueue(Queue[M, M]):
    """
    In memory implementation. Not durable: its messages live in the current process only.

    It has a single consumer, as a queue belongs to one listener: concurrent :meth:`wait_pop` calls on the same
    queue are not supported. :meth:`wait_pop` waits natively, without threads or polling.
    :meth:`push` can be called from any thread.

    It can't be serialised (e.g. pickled), so it can only be persisted with storages that keep objects
    in process, such as :class:`~eric_sse.repository.InMemoryStorage`.
    """
    def __init__(self):
        super().__init__()
        self.__queue: SimpleQueue = SimpleQueue()
        self.__waiter: tuple[asyncio.AbstractEventLoop, asyncio.Future] | None = None

    def pop(self, timeout: float = 0) -> M:
        try:
            return self.__queue.get(block=timeout > 0, timeout=timeout if timeout > 0 else None)
        except Empty:
            raise NoMessagesException from None

    def push(self, message: M) -> None:
        try:
            self.__queue.put(message)
        except Full as e:
            raise RepositoryError(e)

        waiter = self.__waiter
        if waiter is not None:
            loop, future = waiter
            try:
                loop.call_soon_threadsafe(_resolve, future)
            except RuntimeError:
                # Loop already closed
                pass

    async def wait_pop(self, timeout: float) -> M:
        try:
            return self.pop()
        except NoMessagesException:
            pass

        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self.__waiter = (loop, future)
        try:
            # Checks again: a push between the first pop and the waiter registration would be missed otherwise
            try:
                return self.pop()
            except NoMessagesException:
                pass
            try:
                await asyncio.wait_for(future, timeout)
            except asyncio.TimeoutError:
                # A message may have arrived anyway, with its wake-up still pending: the queue decides
                try:
                    return self.pop()
                except NoMessagesException:
                    raise NoMessagesException from None
            # Single consumer: the message that woke us up is still there
            return self.pop()
        finally:
            self.__waiter = None
