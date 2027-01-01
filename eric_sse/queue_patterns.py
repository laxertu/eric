"""
Messaging patterns built on queues and :mod:`~eric_sse.handlers`.
"""
import asyncio
import math
import time
import traceback
from typing import Sequence

import eric_sse
from eric_sse.cancellation import finish
from eric_sse.handlers import QueuingErrorHandler, ListenerErrorHandler
from eric_sse.message import MessageContract
from eric_sse.queues import Queue, InMemoryQueue, _push_to_queues
from eric_sse.exception import ItemNotFound
from eric_sse.repository import KvStorage, InMemoryStorage, _KeyedLocks

logger = eric_sse.get_logger()

# ReliableQueue.pop() doesn't look for expired messages more often than this: it reads all those in flight
_EXPIRED_SEARCH_SECONDS = 1.0


class DeadLetter(MessageContract):
    """
    A message that could not be delivered or processed, plus where it was going and why it failed.

    It wraps the original message: :attr:`id`, :attr:`type` and :attr:`payload` are the original ones,
    and :attr:`message` keeps its class, e.g. a :class:`~eric_sse.message.SignedMessage` with its sender.

    To redeliver it: ``await channel.dispatch(dead_letter.connection_id, dead_letter.message)``.

    :param str connection_id: Id of the connection the message was meant for.
    :param ~eric_sse.message.MessageContract message: The original message.
    :param str error: Description of the error, e.g. ``repr()`` of the exception.
    """

    def __init__(self, connection_id: str, message: MessageContract, error: str):
        self.__connection_id = connection_id
        self.__message = message
        self.__error = error

    @property
    def connection_id(self) -> str:
        """Id of the connection the message was meant for."""
        return self.__connection_id

    @property
    def message(self) -> MessageContract:
        """The original message."""
        return self.__message

    @property
    def error(self) -> str:
        """Description of the error."""
        return self.__error

    @property
    def id(self) -> str | None:
        return self.__message.id

    @property
    def type(self) -> str:
        return self.__message.type

    @property
    def payload(self) -> dict | list | str | int | float | None:
        return self.__message.payload


class DeadLetterHandler(QueuingErrorHandler, ListenerErrorHandler):
    """
    Dead Letter pattern: messages that could not be delivered or processed are pushed to a dead letter queue,
    wrapped in a :class:`DeadLetter`.

    A message is dead-lettered when:

    * pushing it to a listener's queue fails, see :meth:`handle_push_error`;
    * the listener's :meth:`~eric_sse.listener.MessageQueueListener.on_message` fails, see :meth:`handle_on_message_error`.

    Pop errors are not dead-lettered: no message is available when they occur.

    Register the same instance for both kinds of errors::

        dead_letters = DeadLetterHandler()
        channel.add_queuing_error_handler(dead_letters)
        channel.add_listener_error_handler(dead_letters)

    or, for every channel of a repository, with
    :meth:`~eric_sse.builder.ChannelRepositoryBuilder.queuing_error_handler` and
    :meth:`~eric_sse.builder.ChannelRepositoryBuilder.listener_error_handler`.

    If pushing to the dead letter queue fails too, the error is logged and the message is lost:
    the handler never raises, so the original error is the one the channel re-raises or logs.

    A cancellation, e.g. because the client of a stream left, waits for the push to end. If the application shuts down
    during the push, it starts again: the same dead letter may be in the queue twice.

    :param ~eric_sse.queues.Queue queue: The dead letter queue. Defaults to an :class:`~eric_sse.queues.InMemoryQueue`.
    """

    def __init__(self, queue: Queue[DeadLetter, DeadLetter] | None = None):
        self.__queue: Queue[DeadLetter, DeadLetter] = queue if queue is not None else InMemoryQueue()

    @property
    def queue(self) -> Queue[DeadLetter, DeadLetter]:
        """The dead letter queue, e.g. to inspect or redeliver its messages."""
        return self.__queue

    async def handle_push_error(self, connection_id: str, msg: MessageContract, exception: Exception) -> None:
        await finish(lambda: self._dead_letter(connection_id, msg, exception))

    async def handle_on_message_error(self, connection_id: str, msg: MessageContract, exception: Exception) -> None:
        await finish(lambda: self._dead_letter(connection_id, msg, exception))

    async def _dead_letter(self, connection_id: str, msg: MessageContract, exception: Exception) -> None:
        """
        Pushes **msg** to the dead letter queue, wrapped in a :class:`DeadLetter`. Override to change what is stored.

        It may run twice for the same message, see :func:`~eric_sse.cancellation.finish`.
        """
        try:
            await self.__queue.push(DeadLetter(connection_id=connection_id, message=msg, error=repr(exception)))
        except Exception as e:
            logger.debug(''.join(traceback.format_exception(type(e), e, e.__traceback__)))
            logger.error(f"Dead letter lost after {exception!r}: {e!r}")


class ReliableMessage(MessageContract):
    """
    A message popped from a :class:`ReliableQueue`: the original message plus an id to acknowledge it with.

    :attr:`type` and :attr:`payload` are the original ones, and :attr:`message` keeps its class.

    :param str message_id: Id to pass to :meth:`ReliableQueue.ack` or :meth:`ReliableQueue.nack`.
    :param ~eric_sse.message.MessageContract message: The original message.
    :param int deliveries: How many times the message has been popped, this time included.
    """

    def __init__(self, message_id: str, message: MessageContract, deliveries: int = 0):
        self.__id = message_id
        self.__message = message
        self.__deliveries = deliveries

    @property
    def id(self) -> str:
        """Id to acknowledge the message with. It replaces the original message's id, if any."""
        return self.__id

    @property
    def message(self) -> MessageContract:
        """The original message."""
        return self.__message

    @property
    def deliveries(self) -> int:
        """How many times the message has been popped: more than 1 means it is a redelivery."""
        return self.__deliveries

    @property
    def type(self) -> str:
        return self.__message.type

    @property
    def payload(self) -> dict | list | str | int | float | None:
        return self.__message.payload


class ReliableQueue(Queue[MessageContract, ReliableMessage]):
    """
    Reliable Queue pattern: a popped message isn't removed, it is moved to an in-flight storage until it is acknowledged.

    * :meth:`pop` returns a :class:`ReliableMessage`;
    * :meth:`ack` removes it for good, once it has been handled, e.g. when the client confirms it got it;
    * :meth:`nack` puts it back in the queue at once;
    * messages not acknowledged within **visibility_timeout** seconds are put back in the queue by :meth:`requeue_expired`,
      that :meth:`pop` calls before popping, but not every time.

    Searching expired messages reads all those in flight, so :meth:`pop` does it at most once per second, or per
    **visibility_timeout** if it is shorter. An expired message may then be put back up to that much later, plus the time
    that a :meth:`pop` already waiting takes to end, e.g. the **wait_timeout_seconds** of a stream. The first :meth:`pop` of
    each queue object always searches, e.g. after a restart. Call :meth:`requeue_expired` to do it at once.

    Delivery is *at least once*: a message acknowledged after its visibility timeout may already have been put back,
    and is delivered again. Re-queued messages go to the end of the queue.

    If storing a popped message in flight fails, or :meth:`pop` is cancelled meanwhile, the message is put back in the
    queue. If the queue refuses it, it is stored in flight as already expired, and the next :meth:`pop` puts it back. With
    **visibility_timeout** None nothing does it: the message stays visible in :meth:`in_flight`, and :meth:`nack` puts it
    back. It is lost only if both the queue and the storage refuse it, which is logged as an error,
    or if the process crashes after the message has left the queue and before it is in flight.

    It wraps another queue, that keeps the messages waiting to be popped, and a :class:`~eric_sse.repository.KvStorage`
    for in-flight messages. With durable ones, unacknowledged messages survive a restart.
    It can be pickled if both can, so it can be persisted by a queue repository.

    :param ~eric_sse.queues.Queue queue: Queue of messages waiting to be popped. Defaults to an :class:`~eric_sse.queues.InMemoryQueue`.
    :param float | None visibility_timeout: Seconds a popped message can stay unacknowledged. None: until :meth:`nack`.
    :param ~eric_sse.repository.KvStorage in_flight: Storage of popped messages not yet acknowledged. Defaults to an :class:`~eric_sse.repository.InMemoryStorage`.
    """

    def __init__(
            self,
            queue: Queue[ReliableMessage, ReliableMessage] | None = None,
            visibility_timeout: float | None = 30.0,
            in_flight: KvStorage | None = None,
    ):
        self.__queue: Queue[ReliableMessage, ReliableMessage] = queue if queue is not None else InMemoryQueue()
        self.__visibility_timeout = visibility_timeout
        self.__in_flight = in_flight if in_flight is not None else InMemoryStorage()
        self.__locks = _KeyedLocks()  # By message id
        self.__next_search = -math.inf  # Monotonic time from which pop() searches expired messages again

    def __getstate__(self) -> dict:
        state = self.__dict__.copy()
        del state['_ReliableQueue__locks']
        del state['_ReliableQueue__next_search']  # Monotonic times mean nothing in another process
        return state

    def __setstate__(self, state: dict) -> None:
        self.__dict__.update(state)
        self.__locks = _KeyedLocks()  # By message id
        self.__next_search = -math.inf

    async def push(self, message: MessageContract) -> None:
        """Pushes **message**, wrapped in a :class:`ReliableMessage` with a new id."""
        await self.__queue.push(ReliableMessage(eric_sse.generate_uuid(), message))

    @classmethod
    async def push_to_many(cls, pushes: 'Sequence[tuple[ReliableQueue, MessageContract]]') -> list[Exception | None]:
        """Wrapped queues of the same class are pushed together, with their own :meth:`~eric_sse.queues.Queue.push_to_many`."""
        return await _push_to_queues([
            (queue.__queue, ReliableMessage(eric_sse.generate_uuid(), message)) for queue, message in pushes
        ])

    async def pop(self, timeout: float = 0) -> ReliableMessage:
        await self.__requeue_expired_if_due()
        queued = await self.__queue.pop(timeout)
        popped = ReliableMessage(queued.id, queued.message, queued.deliveries + 1)
        deadline = None if self.__visibility_timeout is None else time.time() + self.__visibility_timeout
        try:
            await self.__locks.wait_free(popped.id)  # A nack() putting it back is about to delete its old entry
            await self.__in_flight.upsert(popped.id, {'message': popped, 'deadline': deadline})
        except (Exception, asyncio.CancelledError):
            await finish(lambda: self.__put_back(queued))
            raise
        return popped

    async def __requeue_expired_if_due(self) -> None:
        if self.__visibility_timeout is None or time.monotonic() < self.__next_search:
            return
        # Set before searching, so that concurrent pops don't search too, and a __put_back() meanwhile can reset it
        self.__next_search = time.monotonic() + min(_EXPIRED_SEARCH_SECONDS, self.__visibility_timeout)
        try:
            await self.requeue_expired()
        except (Exception, asyncio.CancelledError):
            self.__next_search = -math.inf
            raise

    async def __put_back(self, queued: ReliableMessage) -> None:
        """It may run twice, see :func:`~eric_sse.cancellation.finish`: at worst the message is delivered again."""
        try:
            await self.__queue.push(queued)
            return
        except Exception as e:
            queue_error = e
        try:
            # Under the lock: a nack() of the same message may be about to delete its old entry, and would delete this one
            async with self.__locks.of(queued.id):
                await self.__in_flight.upsert(queued.id, {'message': queued, 'deadline': 0})  # Already expired
        except Exception as e:
            logger.error(
                f'Message {queued.id} lost, it could be neither put back ({queue_error!r}) nor stored in flight ({e!r})'
            )
        else:
            self.__next_search = -math.inf  # The next pop() finds it
            logger.warning(f'Message {queued.id} could not be put back, it is in flight as expired: {queue_error!r}')

    async def __fetch_in_flight(self, message_id: str) -> dict | None:
        try:
            return await self.__in_flight.fetch_one(message_id)
        except ItemNotFound:
            return None

    @staticmethod
    def __is_expired(entry: dict, now: float) -> bool:
        return entry['deadline'] is not None and entry['deadline'] <= now

    async def ack(self, message_id: str) -> bool:
        """
        Acknowledges a popped message, that is removed for good.

        Returns False if it isn't in flight: unknown, already acknowledged, or put back in the queue.
        """
        async with self.__locks.of(message_id):
            if await self.__fetch_in_flight(message_id) is None:
                return False
            await self.__in_flight.delete(message_id)
        return True

    async def nack(self, message_id: str) -> bool:
        """
        Puts a popped message back in the queue at once.

        Returns False if it isn't in flight: unknown, already acknowledged, or put back in the queue.
        Errors of the wrapped queue are raised, and the message stays in flight.
        """
        return await self.__requeue(message_id)

    async def __requeue(self, message_id: str, expired_at: float | None = None) -> bool:
        """
        :param expired_at: Only if the message had expired at that time.
        """
        async with self.__locks.of(message_id):
            entry = await self.__fetch_in_flight(message_id)
            if entry is None or (expired_at is not None and not self.__is_expired(entry, expired_at)):
                return False
            # Pushed before deleting, so that a failure in between repeats the message instead of losing it. Under the
            # lock, or a consumer popping it meanwhile would have its new in-flight entry deleted.
            await self.__queue.push(entry['message'])
            await self.__in_flight.delete(message_id)
        return True

    async def requeue_expired(self) -> int:
        """Puts back in the queue messages not acknowledged within the visibility timeout. Returns how many."""
        if self.__visibility_timeout is None:
            return 0
        now = time.time()
        expired = [
            entry['message'].id for entry in await self.__in_flight.fetch_by_prefix('')
            if self.__is_expired(entry, now)
        ]
        requeued = 0
        for message_id in expired:
            # Checked again: meanwhile it may have been put back and delivered to somebody else, with a new deadline
            requeued += await self.__requeue(message_id, expired_at=now)
        return requeued

    async def in_flight(self) -> list[ReliableMessage]:
        """Popped messages not yet acknowledged."""
        return [entry['message'] for entry in await self.__in_flight.fetch_by_prefix('')]
