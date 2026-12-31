import asyncio
import contextvars
import threading
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from queue import SimpleQueue, Empty, Full
from typing import Generic, Sequence

from eric_sse import get_logger
from eric_sse.message import M, MessageContract, MIn, MOut
from eric_sse.exception import NoMessagesException, RepositoryError

logger = get_logger()

# Not the default executor of the event loop: idle streams can keep all its threads waiting, see Queue.wait_pop
_push_executor = ThreadPoolExecutor(max_workers=8, thread_name_prefix='eric-push')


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

    async def push_async(self, message: MIn) -> None:
        """
        Pushes a message without blocking the event loop.

        The default implementation runs :meth:`push` in a worker thread. Override it with a native async push when
        possible, as threads limit how many messages can be pushed at once. Subclasses inherit the override: if one of
        them redefines :meth:`push`, it must redefine this method too.

        If it is cancelled, the message may have been pushed or not.
        """
        run = contextvars.copy_context().run
        await asyncio.get_running_loop().run_in_executor(_push_executor, run, self.push, message)

    @classmethod
    def push_to_many(cls, pushes: 'Sequence[tuple[Queue[MIn, MOut], MIn]]') -> list[Exception | None]:
        """
        Pushes each message to its queue, for backends that can do it in fewer calls, e.g. in a single round trip.

        Queues that don't override it are pushed one by one. If a class does, broadcasts call it once with all the queues
        of that class. Subclasses inherit the override: if one of them redefines :meth:`push`, it must
        redefine this method too.

        Channels call it through :meth:`push_to_many_async`.

        :param pushes: Pairs of queue and message. Queues are instances of this very class.
        :return: The error of each push, in the same order, or None if it succeeded. An error must not stop the others.
        """
        errors: list[Exception | None] = []
        for queue, message in pushes:
            try:
                queue.push(message)
                errors.append(None)
            except Exception as e:
                errors.append(e)
        return errors

    @classmethod
    async def push_to_many_async(cls, pushes: 'Sequence[tuple[Queue[MIn, MOut], MIn]]') -> list[Exception | None]:
        """
        As :meth:`push_to_many`, with the same parameters and result, without blocking the event loop.

        The default implementation runs :meth:`push_to_many` in a worker thread: a single one for all the queues. Override
        it if the backend has a native async client. Subclasses inherit the override: if one of them redefines
        :meth:`push` or :meth:`push_to_many`, it must redefine this method too.

        If it is cancelled, each message may have been pushed or not.
        """
        run = contextvars.copy_context().run
        return await asyncio.get_running_loop().run_in_executor(_push_executor, run, cls.push_to_many, pushes)

    async def wait_pop(self, timeout: float) -> MOut:
        """
        Waits for the next message without blocking the event loop.

        The default implementation runs :meth:`pop` with **timeout** in a worker thread, so it takes one thread
        per waiting call. Override it with a native async wait when possible.

        Cancelling it doesn't stop that thread, that keeps waiting until **timeout**. If it gets a message, it puts it
        back with :meth:`push`, so at the end of the queue. Override this method if :meth:`push` doesn't accept what
        :meth:`pop` returns.

        :param timeout: Seconds to wait for a message. With 0 it returns a message already queued, or raises at once.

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


async def _push_to_queues(pushes: Sequence[tuple[Queue, MessageContract]]) -> list[Exception | None]:
    """
    Pushes to queues of any class, with one :meth:`Queue.push_to_many_async` call per class. Same result as that method,
    but it never raises: if a call fails as a whole, its error is the one of each of its pushes.
    """
    positions: dict[type[Queue], list[int]] = {}
    for position, (queue, _) in enumerate(pushes):
        positions.setdefault(type(queue), []).append(position)

    errors: list[Exception | None] = [None] * len(pushes)
    for queue_class, batch in positions.items():
        try:
            batch_errors = await queue_class.push_to_many_async([pushes[position] for position in batch])
        except Exception as e:
            batch_errors = [e] * len(batch)
        for position, error in zip(batch, batch_errors):
            errors[position] = error
    return errors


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

    async def push_async(self, message: M) -> None:
        self.push(message)  # Nothing to wait for

    @classmethod
    async def push_to_many_async(cls, pushes: 'Sequence[tuple[InMemoryQueue[M], M]]') -> list[Exception | None]:
        return cls.push_to_many(pushes)  # Nothing to wait for

    async def wait_pop(self, timeout: float) -> M:
        try:
            return self.pop()
        except NoMessagesException:
            if timeout <= 0:
                raise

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
