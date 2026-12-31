import pickle
import threading
import time
from typing import Any, Callable, Iterable
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.connection import Connection
from eric_sse.exception import ItemNotFound, NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message, MessageContract, SignedMessage
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import DeadLetterHandler, ReliableQueue
from eric_sse.queues import InMemoryQueue, Queue
from eric_sse.repository import ChannelRepository, InMemoryStorage, KvStorage
from eric_sse.contracts.reliable_queue import ReliableQueueContract
from eric_sse.contracts.doubles import BrokenListener, BrokenQueue


def build_channels(
        dead_letters: DeadLetterHandler,
        listener_factory: Callable[[], MessageQueueListener] = MessageQueueListener,
        queue_factory: Callable[[], Queue] = InMemoryQueue
) -> ChannelRepository[SSEChannel]:
    return (
        ChannelRepositoryBuilder(SSEChannel)
        .listeners(listener_factory)
        .queues(queue_factory)
        .queuing_error_handler(dead_letters)
        .listener_error_handler(dead_letters)
        .build()
    )


def subscribe(channel: SSEChannel) -> Connection:
    connection = channel.add_connection()
    connection.listener.start()
    return connection


class DeadLetterHandlerTestCase(IsolatedAsyncioTestCase):

    async def test_message_that_cannot_be_queued_is_dead_lettered_and_the_error_raised(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.dispatch(connection.id, Message(msg_type='test', msg_payload='hello'))

        dead_letter = dead_letters.queue.pop()
        self.assertEqual(connection.id, dead_letter.connection_id)
        self.assertEqual(('test', 'hello'), (dead_letter.type, dead_letter.payload))
        self.assertEqual("RuntimeError('push failed')", dead_letter.error)

    async def test_broadcast_dead_letters_only_messages_that_cannot_be_queued(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters).create({})
        healthy = subscribe(channel)
        broken = Connection(listener=MessageQueueListener(), queue=BrokenQueue())
        channel.register_connection(broken)

        await channel.broadcast(Message(msg_type='test'))

        self.assertEqual('test', (await channel.wait_next(healthy.id, 0)).type)
        self.assertEqual(broken.id, dead_letters.queue.pop().connection_id)
        with self.assertRaises(NoMessagesException):
            dead_letters.queue.pop()

    async def test_messages_the_listener_fails_to_handle_are_dead_lettered(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='first'))
        await channel.dispatch(connection.id, Message(msg_type='second'))

        await channel.wait_next(connection.id, 0)
        await channel.wait_next(connection.id, timeout=0.01)

        first, second = dead_letters.queue.pop(), dead_letters.queue.pop()
        self.assertEqual(('first', connection.id), (first.type, first.connection_id))
        self.assertEqual(('second', connection.id), (second.type, second.connection_id))
        self.assertEqual("RuntimeError('on_message failed')", first.error)

    async def test_failed_reads_are_not_dead_lettered(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.wait_next(connection.id, 0)

        with self.assertRaises(NoMessagesException):
            dead_letters.queue.pop()

    async def test_dead_letters_go_to_the_given_queue(self):
        queue = InMemoryQueue()
        channel = build_channels(DeadLetterHandler(queue), queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.dispatch(connection.id, Message(msg_type='test'))

        self.assertEqual('test', queue.pop().type)

    async def test_lost_dead_letter_is_logged_and_the_original_error_raised(self):
        channel = build_channels(DeadLetterHandler(BrokenQueue()), queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertLogs(level='ERROR'):
            with self.assertRaises(RuntimeError) as raised:
                await channel.dispatch(connection.id, Message(msg_type='test'))

        self.assertEqual('push failed', str(raised.exception))

    async def test_lost_dead_letter_does_not_stop_delivery(self):
        channel = build_channels(DeadLetterHandler(BrokenQueue()), listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='test'))

        with self.assertLogs(level='ERROR'):
            self.assertEqual('test', (await channel.wait_next(connection.id, 0)).type)

    async def test_channels_loaded_from_persistence_dead_letter_too(self):
        dead_letters = DeadLetterHandler()
        channels = build_channels(dead_letters, listener_factory=BrokenListener)
        channel = channels.create({})
        channels.persist(channel)
        loaded = channels.load_one(channel.id)
        connection = subscribe(loaded)
        await loaded.dispatch(connection.id, Message(msg_type='test'))

        await loaded.wait_next(connection.id, 0)

        self.assertEqual('test', dead_letters.queue.pop().type)

    async def test_dead_letter_keeps_the_original_message(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.dispatch(connection.id, SignedMessage(sender_id='producer', msg_type='test', msg_id='m1'))

        dead_letter = dead_letters.queue.pop()
        self.assertEqual('m1', dead_letter.id)
        self.assertEqual('producer', dead_letter.message.sender_id)

    async def test_dead_letter_can_be_delivered_again(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='test', msg_payload='hello'))
        await channel.wait_next(connection.id, 0)

        dead_letter = dead_letters.queue.pop()
        await channel.dispatch(dead_letter.connection_id, dead_letter.message)

        redelivered = await channel.wait_next(connection.id, 0)
        self.assertEqual(('test', 'hello'), (redelivered.type, redelivered.payload))


class PicklingStorage(KvStorage):
    """Keeps values pickled, as an out-of-process storage would."""
    def __init__(self):
        self.items: dict[str, bytes] = {}

    def fetch_by_prefix(self, prefix: str) -> Iterable[Any]:
        return [pickle.loads(value) for key, value in list(self.items.items()) if key.startswith(prefix)]

    def upsert(self, key: str, value: Any):
        self.items[key] = pickle.dumps(value)

    def fetch_one(self, key: str) -> Any:
        try:
            return pickle.loads(self.items[key])
        except KeyError:
            raise ItemNotFound(key=key) from None

    def delete(self, key: str):
        self.items.pop(key, None)


class PicklableQueue(Queue):
    """Waits for messages by polling: no lock to drop when pickled."""
    def __init__(self):
        self.items = []

    def pop(self, timeout: float = 0) -> MessageContract:
        deadline = time.monotonic() + timeout
        while not self.items:
            if time.monotonic() >= deadline:
                raise NoMessagesException
            time.sleep(0.001)
        return self.items.pop(0)

    def push(self, message: MessageContract) -> None:
        self.items.append(message)


class DefaultReliableQueueTestCase(ReliableQueueContract, IsolatedAsyncioTestCase):
    def create_builder(self, visibility_timeout: float | None) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel).queues(lambda: ReliableQueue(visibility_timeout=visibility_timeout))

    def channel_data(self) -> dict:
        return {}


class PickledReliableQueueTestCase(ReliableQueueContract, IsolatedAsyncioTestCase):
    """Custom inner queue and in-flight storage, persisted pickled."""
    def create_builder(self, visibility_timeout: float | None) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, PicklingStorage()).queues(
            lambda: ReliableQueue(PicklableQueue(), visibility_timeout=visibility_timeout, in_flight=InMemoryStorage())
        )

    def channel_data(self) -> dict:
        return {}


class UnreliableBackendQueue(InMemoryQueue):
    """Fails to push while **down** is set, as a queue whose backend is unreachable."""
    down = False

    def push(self, message: MessageContract) -> None:
        if self.down:
            raise ConnectionError('backend down')
        super().push(message)


class UndeletableStorage(InMemoryStorage):
    """Fails to delete: what remains is what a crash just before the deletion would leave."""
    def delete(self, key: str):
        raise ConnectionError('backend down')


class QueueWithEagerConsumer(InMemoryQueue):
    """Once **on_pushed** is set, runs it in another thread as soon as a message is pushed."""
    on_pushed: Callable[[], None] | None = None
    consumer: threading.Thread | None = None

    def push(self, message: MessageContract) -> None:
        super().push(message)
        if self.on_pushed is not None:
            self.consumer = threading.Thread(target=self.on_pushed)
            self.consumer.start()
            self.consumer.join(timeout=0.1)  # Time to go as far as it can before push() returns


class RequeueFailuresTestCase(TestCase):
    """A message being put back in the queue is never lost, whatever fails meanwhile."""

    def test_rejected_message_stays_in_flight_if_it_cannot_be_put_back(self):
        backend = UnreliableBackendQueue()
        queue = ReliableQueue(backend)
        queue.push(Message(msg_type='test'))
        msg = queue.pop()

        backend.down = True
        with self.assertRaises(ConnectionError):
            queue.nack(msg.id)
        backend.down = False

        self.assertEqual([msg.id], [m.id for m in queue.in_flight()])
        self.assertTrue(queue.nack(msg.id))
        self.assertEqual(msg.id, queue.pop().id)

    def test_expired_messages_stay_in_flight_if_they_cannot_be_put_back(self):
        backend = UnreliableBackendQueue()
        queue = ReliableQueue(backend, visibility_timeout=0.01)
        queue.push(Message(msg_type='first'))
        queue.push(Message(msg_type='second'))
        ids = {queue.pop().id, queue.pop().id}
        time.sleep(0.02)

        backend.down = True
        with self.assertRaises(ConnectionError):
            queue.requeue_expired()
        backend.down = False

        self.assertEqual(ids, {m.id for m in queue.in_flight()})
        self.assertEqual(2, queue.requeue_expired())

    def test_message_is_waiting_again_before_it_leaves_the_in_flight_storage(self):
        queue = ReliableQueue(in_flight=UndeletableStorage())
        queue.push(Message(msg_type='test'))
        msg = queue.pop()

        with self.assertRaises(ConnectionError):
            queue.nack(msg.id)

        self.assertEqual(msg.id, queue.pop().id)

    def test_message_popped_while_being_put_back_is_in_flight_again(self):
        inner = QueueWithEagerConsumer()
        queue = ReliableQueue(inner)
        queue.push(Message(msg_type='test'))
        msg = queue.pop()
        redelivered = []
        inner.on_pushed = lambda: redelivered.append(queue.pop())

        queue.nack(msg.id)
        inner.consumer.join(timeout=2)

        self.assertEqual([(msg.id, 2)], [(m.id, m.deliveries) for m in redelivered])
        self.assertEqual([(msg.id, 2)], [(m.id, m.deliveries) for m in queue.in_flight()])
