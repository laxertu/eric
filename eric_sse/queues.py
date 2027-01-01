import asyncio
from abc import ABC, abstractmethod
from collections import deque
from typing import Generic, Sequence

from eric_sse import get_logger
from eric_sse.message import M, MessageContract, MIn, MOut
from eric_sse.exception import NoMessagesException

logger = get_logger()


class Queue(ABC, Generic[MIn, MOut]):
    """
    Abstract base class for queues (FIFO).

    Generic on the type of messages pushed (**MIn**) and popped (**MOut**), e.g. ``Queue[SignedMessage, SignedMessage]``.
    They differ when a queue transforms messages, as :class:`~eric_sse.queue_patterns.ReliableQueue` does.
    Plain ``Queue`` holds any message.

    Implementations must provide :meth:`pop` and :meth:`push`. Override :meth:`push_to_many` too if the backend can push to
    many queues in one call.

    Methods run on the event loop, and must not block it: use an async client, or run a blocking one in a thread.

    A cancelled call **must not change the queue after it has ended**, e.g. push a message later. Neither an async client
    nor ``asyncio.to_thread`` is enough by itself: the request may have already been sent, and the server apply it later,
    and threads go on after a cancellation. Check what the client does when it is cancelled, or wait for the call to end
    with :func:`~eric_sse.cancellation.finish`::

        async def push(self, message):
            await finish(lambda: asyncio.get_running_loop().run_in_executor(None, self.client.rpush, self.key, message))

    See ``SqliteQueue`` in ``examples/tutorial_kv_storage.py``.
    """

    @abstractmethod
    async def push(self, message: MIn) -> None:
        """Adds a message. If it is cancelled, the message may have been pushed or not."""
        ...

    @abstractmethod
    async def pop(self, timeout: float = 0) -> MOut:
        """
        Next message from the queue.

        If it is cancelled, e.g. because the client of a stream left, no message must be lost: either it stays in the
        queue, or it is put back. This matters when the backend goes on after the cancellation, as threads do, and servers
        that have already got the request: they may still take a message. :func:`~eric_sse.cancellation.finish`
        helps with it, see ``SqliteQueue`` in ``examples/tutorial_kv_storage.py``.

        :param timeout: Seconds to wait for a message. With 0 it returns a message already queued, or raises at once.

        Raises a :class:`~eric_sse.exception.NoMessagesException` if no message is available, after waiting
        **timeout** seconds.
        """
        ...

    @classmethod
    async def push_to_many(cls, pushes: 'Sequence[tuple[Queue[MIn, MOut], MIn]]') -> list[Exception | None]:
        """
        Pushes each message to its queue, for backends that can do it in fewer calls, e.g. in a single round trip.

        Queues that don't override it are pushed one by one, with :meth:`push`. Broadcasts call it once per class,
        with all the queues of that class. Subclasses inherit the override: if one of them redefines :meth:`push`, it
        must redefine this method too.

        If it is cancelled, each message may have been pushed or not.

        :param pushes: Pairs of queue and message. Queues are instances of this very class.
        :return: The error of each push, in the same order, or None if it succeeded. An error must not stop the others.
        """
        errors: list[Exception | None] = []
        for queue, message in pushes:
            try:
                await queue.push(message)
                errors.append(None)
            except Exception as e:
                errors.append(e)
        return errors


async def _push_to_queues(pushes: Sequence[tuple[Queue, MessageContract]]) -> list[Exception | None]:
    """
    Pushes to queues of any class, with one :meth:`Queue.push_to_many` call per class. Same result as that method,
    but it never raises: if a call fails as a whole, its error is the one of each of its pushes.
    """
    classes = list(dict.fromkeys([type(queue) for queue, _ in pushes]))
    if len(classes) == 1:  # The usual case: grouping would make broadcasts in memory slower
        return await _push_batch(classes[0], pushes)

    errors: list[Exception | None] = [None] * len(pushes)
    for queue_class in classes:
        positions = [position for position, (queue, _) in enumerate(pushes) if type(queue) is queue_class]
        batch_errors = await _push_batch(queue_class, [pushes[position] for position in positions])
        for position, error in zip(positions, batch_errors):
            errors[position] = error
    return errors


async def _push_batch(
        queue_class: type[Queue], pushes: Sequence[tuple[Queue, MessageContract]]
) -> list[Exception | None]:
    try:
        return await queue_class.push_to_many(pushes)
    except Exception as e:
        return [e] * len(pushes)


class InMemoryQueue(Queue[M, M]):
    """
    In memory implementation. Not durable: its messages live in the current process only.

    It has a single consumer, as a queue belongs to one listener: concurrent :meth:`pop` calls with a timeout on the same
    queue are not supported.

    It is not thread-safe. From other threads use the event loop of its consumer, e.g.
    ``asyncio.run_coroutine_threadsafe(channel.dispatch(connection_id, message), loop)``.

    It can't be serialised (e.g. pickled), so it can only be persisted with storages that keep objects
    in process, such as :class:`~eric_sse.repository.InMemoryStorage`.
    """
    def __init__(self):
        super().__init__()
        self.__messages: deque[M] = deque()
        self.__waiter: asyncio.Future[None] | None = None

    def __getstate__(self):
        raise TypeError(f'{type(self).__name__} can not be serialised: its messages live in this process only')

    async def push(self, message: M) -> None:
        self.__messages.append(message)
        waiter = self.__waiter
        if waiter is not None and not waiter.done():
            try:
                waiter.set_result(None)
            except RuntimeError:
                pass  # The event loop of an abandoned pop has been closed

    async def pop(self, timeout: float = 0) -> M:
        if not self.__messages and timeout > 0:
            self.__waiter = asyncio.get_running_loop().create_future()
            try:
                # Unlike wait_for(), it never hides a cancellation. It only waits: the message is still in the queue
                await asyncio.wait([self.__waiter], timeout=timeout)
            finally:
                self.__waiter = None
        try:
            return self.__messages.popleft()
        except IndexError:
            raise NoMessagesException from None
