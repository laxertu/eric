import asyncio
import pickle
import time
from typing import Any, Awaitable, Callable, Iterable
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

        dead_letter = await dead_letters.queue.pop()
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
        self.assertEqual(broken.id, (await dead_letters.queue.pop()).connection_id)
        with self.assertRaises(NoMessagesException):
            await dead_letters.queue.pop()

    async def test_messages_the_listener_fails_to_handle_are_dead_lettered(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='first'))
        await channel.dispatch(connection.id, Message(msg_type='second'))

        await channel.wait_next(connection.id, 0)
        await channel.wait_next(connection.id, timeout=0.01)

        first, second = await dead_letters.queue.pop(), await dead_letters.queue.pop()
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
            await dead_letters.queue.pop()

    async def test_dead_letters_go_to_the_given_queue(self):
        queue = InMemoryQueue()
        channel = build_channels(DeadLetterHandler(queue), queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.dispatch(connection.id, Message(msg_type='test'))

        self.assertEqual('test', (await queue.pop()).type)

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
        await channels.persist(channel)
        loaded = await channels.load_one(channel.id)
        connection = subscribe(loaded)
        await loaded.dispatch(connection.id, Message(msg_type='test'))

        await loaded.wait_next(connection.id, 0)

        self.assertEqual('test', (await dead_letters.queue.pop()).type)

    async def test_dead_letter_keeps_the_original_message(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, queue_factory=BrokenQueue).create({})
        connection = subscribe(channel)

        with self.assertRaises(RuntimeError):
            await channel.dispatch(connection.id, SignedMessage(sender_id='producer', msg_type='test', msg_id='m1'))

        dead_letter = await dead_letters.queue.pop()
        self.assertEqual('m1', dead_letter.id)
        self.assertEqual('producer', dead_letter.message.sender_id)

    async def test_dead_letter_can_be_delivered_again(self):
        dead_letters = DeadLetterHandler()
        channel = build_channels(dead_letters, listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='test', msg_payload='hello'))
        await channel.wait_next(connection.id, 0)

        dead_letter = await dead_letters.queue.pop()
        await channel.dispatch(dead_letter.connection_id, dead_letter.message)

        redelivered = await channel.wait_next(connection.id, 0)
        self.assertEqual(('test', 'hello'), (redelivered.type, redelivered.payload))


class SlowQueue(InMemoryQueue):
    """Takes a while to push, as a remote backend does."""
    async def push(self, message):
        await asyncio.sleep(0.05)
        await super().push(message)


class CancelledWhileDeadLettering(TestCase):
    """A message that failed has already left its queue, or never entered it: only the dead letter is left of it."""

    async def start_failing_delivery(self, dead_letters: DeadLetterHandler) -> asyncio.Task:
        channel = build_channels(dead_letters, listener_factory=BrokenListener).create({})
        connection = subscribe(channel)
        await channel.dispatch(connection.id, Message(msg_type='test'))
        delivery = asyncio.create_task(channel.wait_next(connection.id, 0))
        await asyncio.sleep(0.01)
        return delivery

    async def start_failing_dispatch(self, dead_letters: DeadLetterHandler) -> asyncio.Task:
        channel = build_channels(dead_letters, queue_factory=BrokenQueue).create({})
        dispatch = asyncio.create_task(channel.dispatch(subscribe(channel).id, Message(msg_type='test')))
        await asyncio.sleep(0.01)
        return dispatch

    def test_dead_letter_is_kept_when_the_client_leaves(self):
        async def leave(start) -> str:
            dead_letters = DeadLetterHandler(SlowQueue())
            task = await start(dead_letters)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            return (await dead_letters.queue.pop()).type

        for start in (self.start_failing_delivery, self.start_failing_dispatch):
            with self.subTest(start=start.__name__):
                self.assertEqual('test', asyncio.run(leave(start)))

    def test_dead_letter_is_kept_when_the_application_shuts_down(self):
        async def shut_down(start, dead_letters: DeadLetterHandler, client_left: bool):
            task = await start(dead_letters)
            if client_left:
                task.cancel()
                await asyncio.sleep(0.01)
            # asyncio.run() cancels what is still running

        for start in (self.start_failing_delivery, self.start_failing_dispatch):
            for client_left in (False, True):
                with self.subTest(start=start.__name__, client_left=client_left):
                    dead_letters = DeadLetterHandler(SlowQueue())

                    asyncio.run(shut_down(start, dead_letters, client_left))

                    self.assertEqual('test', asyncio.run(dead_letters.queue.pop()).type)


class PicklingStorage(KvStorage):
    """Keeps values pickled, as an out-of-process storage would."""
    def __init__(self):
        self.items: dict[str, bytes] = {}

    async def fetch_by_prefix(self, prefix: str) -> Iterable[Any]:
        return [pickle.loads(value) for key, value in list(self.items.items()) if key.startswith(prefix)]

    async def upsert(self, key: str, value: Any):
        self.items[key] = pickle.dumps(value)

    async def fetch_one(self, key: str) -> Any:
        try:
            return pickle.loads(self.items[key])
        except KeyError:
            raise ItemNotFound(key=key) from None

    async def delete(self, key: str):
        self.items.pop(key, None)


class PicklableQueue(Queue):
    """Waits for messages by polling: no lock to drop when pickled."""
    def __init__(self):
        self.items = []

    async def pop(self, timeout: float = 0) -> MessageContract:
        deadline = time.monotonic() + timeout
        while not self.items:
            if time.monotonic() >= deadline:
                raise NoMessagesException
            await asyncio.sleep(0.001)
        return self.items.pop(0)

    async def push(self, message: MessageContract) -> None:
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

    async def push(self, message: MessageContract) -> None:
        if self.down:
            raise ConnectionError('backend down')
        await super().push(message)


class UndeletableStorage(InMemoryStorage):
    """Fails to delete: what remains is what a crash just before the deletion would leave."""
    async def delete(self, key: str):
        raise ConnectionError('backend down')


class QueueWithEagerConsumer(InMemoryQueue):
    """Once **on_pushed** is set, runs it as soon as a message is pushed."""
    on_pushed: Callable[[], Awaitable[None]] | None = None
    consumer: asyncio.Task | None = None

    async def push(self, message: MessageContract) -> None:
        await super().push(message)
        if self.on_pushed is not None:
            self.consumer = asyncio.create_task(self.on_pushed())
            await asyncio.wait([self.consumer], timeout=0.1)  # Time to go as far as it can before push() returns


class RequeueFailuresTestCase(IsolatedAsyncioTestCase):
    """A message being put back in the queue is never lost, whatever fails meanwhile."""

    async def test_rejected_message_stays_in_flight_if_it_cannot_be_put_back(self):
        backend = UnreliableBackendQueue()
        queue = ReliableQueue(backend)
        await queue.push(Message(msg_type='test'))
        msg = await queue.pop()

        backend.down = True
        with self.assertRaises(ConnectionError):
            await queue.nack(msg.id)
        backend.down = False

        self.assertEqual([msg.id], [m.id for m in await queue.in_flight()])
        self.assertTrue(await queue.nack(msg.id))
        self.assertEqual(msg.id, (await queue.pop()).id)

    async def test_expired_messages_stay_in_flight_if_they_cannot_be_put_back(self):
        backend = UnreliableBackendQueue()
        queue = ReliableQueue(backend, visibility_timeout=0.01)
        await queue.push(Message(msg_type='first'))
        await queue.push(Message(msg_type='second'))
        ids = {(await queue.pop()).id, (await queue.pop()).id}
        time.sleep(0.02)

        backend.down = True
        with self.assertRaises(ConnectionError):
            await queue.requeue_expired()
        backend.down = False

        self.assertEqual(ids, {m.id for m in await queue.in_flight()})
        self.assertEqual(2, await queue.requeue_expired())

    async def test_message_is_waiting_again_before_it_leaves_the_in_flight_storage(self):
        queue = ReliableQueue(in_flight=UndeletableStorage())
        await queue.push(Message(msg_type='test'))
        msg = await queue.pop()

        with self.assertRaises(ConnectionError):
            await queue.nack(msg.id)

        self.assertEqual(msg.id, (await queue.pop()).id)

    async def test_message_popped_while_being_put_back_is_in_flight_again(self):
        inner = QueueWithEagerConsumer()
        queue = ReliableQueue(inner)
        await queue.push(Message(msg_type='test'))
        msg = await queue.pop()
        redelivered = []

        async def consume():
            redelivered.append(await queue.pop())

        inner.on_pushed = consume

        await queue.nack(msg.id)
        await asyncio.wait_for(inner.consumer, timeout=2)

        self.assertEqual([(msg.id, 2)], [(m.id, m.deliveries) for m in redelivered])
        self.assertEqual([(msg.id, 2)], [(m.id, m.deliveries) for m in await queue.in_flight()])


class SlowStorage(InMemoryStorage):
    """As an in-flight storage with a remote backend. While **down** is set it can't store anything."""
    down = False

    def __init__(self):
        super().__init__()
        self.storing = asyncio.Event()

    async def upsert(self, key: str, value: Any):
        self.storing.set()
        await asyncio.sleep(0.05)
        if self.down:
            raise ConnectionError('backend down')
        await super().upsert(key, value)


class FailsToStoreOnce(SlowStorage):
    """As a remote backend unreachable for a moment."""
    down = True

    async def upsert(self, key: str, value: Any):
        try:
            await super().upsert(key, value)
        finally:
            self.down = False


class SlowToDeleteStorage(InMemoryStorage):
    """Deletes only once **go_on** is set."""
    def __init__(self):
        super().__init__()
        self.deleting = asyncio.Event()
        self.go_on = asyncio.Event()

    async def delete(self, key: str):
        self.deleting.set()
        await self.go_on.wait()
        await super().delete(key)


class SlowToPutBackQueue(InMemoryQueue):
    async def push(self, message: MessageContract) -> None:
        await asyncio.sleep(0.05)
        await super().push(message)


class PausedScanStorage(InMemoryStorage):
    """While **paused** is set, a search gives its result only after **go_on**, as a slow answer of a remote backend."""
    def __init__(self):
        super().__init__()
        self.paused = False
        self.scanned = asyncio.Event()
        self.go_on = asyncio.Event()

    async def fetch_by_prefix(self, prefix: str) -> list[Any]:
        found = await super().fetch_by_prefix(prefix)
        if self.paused:
            self.paused = False
            self.scanned.set()
            await self.go_on.wait()
        return found


class SearchableStorage(InMemoryStorage):
    """Counts searches, that take a while. They fail while **down** is set."""
    def __init__(self):
        super().__init__()
        self.searches = 0
        self.down = False

    async def fetch_by_prefix(self, prefix: str) -> list[Any]:
        self.searches += 1
        await asyncio.sleep(0.001)
        if self.down:
            raise ConnectionError('backend down')
        return await super().fetch_by_prefix(prefix)


class ExpiredMessagesTestCase(IsolatedAsyncioTestCase):

    async def test_a_message_delivered_again_during_the_search_of_expired_ones_is_left_to_its_new_consumer(self):
        storage = PausedScanStorage()
        queue = ReliableQueue(in_flight=storage, visibility_timeout=0.05)
        await queue.push(Message(msg_type='test'))
        await queue.pop()
        await asyncio.sleep(0.06)
        storage.paused = True
        requeuing = asyncio.create_task(queue.requeue_expired())
        await storage.scanned.wait()

        redelivered = await queue.pop()  # Finds it expired too
        storage.go_on.set()

        self.assertEqual(0, await requeuing)
        self.assertEqual(2, redelivered.deliveries)
        self.assertTrue(await queue.ack(redelivered.id))


class SearchingExpiredMessagesTestCase(IsolatedAsyncioTestCase):
    """Searching expired messages reads all those in flight, so pop() doesn't do it every time."""

    def setUp(self):
        self.waiting = InMemoryQueue()
        self.in_flight = SearchableStorage()

    def create_queue(self, visibility_timeout: float) -> ReliableQueue:
        """Each one is as a process of an application: they share messages."""
        return ReliableQueue(self.waiting, visibility_timeout=visibility_timeout, in_flight=self.in_flight)

    async def leave_an_expired_message(self) -> str:
        """Somebody else pops it, and never acknowledges it."""
        queue = self.create_queue(visibility_timeout=0.01)
        await queue.push(Message(msg_type='test'))
        msg = await queue.pop()
        await asyncio.sleep(0.02)
        self.in_flight.searches = 0
        return msg.id

    async def test_consecutive_pops_search_once(self):
        queue = self.create_queue(visibility_timeout=30)
        for _ in range(20):
            await queue.push(Message(msg_type='test'))

        for _ in range(20):
            await queue.pop()

        self.assertEqual(1, self.in_flight.searches)

    async def test_concurrent_pops_search_once(self):
        queue = self.create_queue(visibility_timeout=30)
        for _ in range(5):
            await queue.push(Message(msg_type='test'))

        await asyncio.gather(*[queue.pop() for _ in range(5)])

        self.assertEqual(1, self.in_flight.searches)

    async def test_an_expired_message_waits_about_a_second_at_most_even_if_the_timeout_is_longer(self):
        queue = self.create_queue(visibility_timeout=30)
        with self.assertRaises(NoMessagesException):
            await queue.pop()
        message_id = await self.leave_an_expired_message()

        await asyncio.sleep(1)

        self.assertEqual(message_id, (await queue.pop()).id)

    async def test_an_application_can_search_at_any_time(self):
        queue = self.create_queue(visibility_timeout=30)
        with self.assertRaises(NoMessagesException):
            await queue.pop()
        message_id = await self.leave_an_expired_message()

        self.assertEqual(1, await queue.requeue_expired())

        self.assertEqual(message_id, (await queue.pop()).id)

    async def test_expired_messages_are_delivered_at_once_after_a_restart(self):
        self.waiting = PicklableQueue()
        queue = self.create_queue(visibility_timeout=30)
        with self.assertRaises(NoMessagesException):
            await queue.pop()
        message_id = await self.leave_an_expired_message()

        restarted = pickle.loads(pickle.dumps(queue))

        self.assertEqual(message_id, (await restarted.pop()).id)

    async def test_a_search_that_fails_is_repeated_by_the_next_pop(self):
        message_id = await self.leave_an_expired_message()
        queue = self.create_queue(visibility_timeout=30)
        self.in_flight.down = True
        with self.assertRaises(ConnectionError):
            await queue.pop()
        self.in_flight.down = False

        self.assertEqual(message_id, (await queue.pop()).id)

    async def test_a_search_that_is_cancelled_is_repeated_by_the_next_pop(self):
        message_id = await self.leave_an_expired_message()
        queue = self.create_queue(visibility_timeout=30)
        popping = asyncio.create_task(queue.pop())
        await asyncio.sleep(0)
        popping.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await popping

        self.assertEqual(message_id, (await queue.pop()).id)


class PoppingFailuresTestCase(IsolatedAsyncioTestCase):
    """A message that has left the queue is never lost before it is in flight."""

    async def pop_until_storing(self, storage: SlowStorage, queue: ReliableQueue) -> asyncio.Task:
        popping = asyncio.create_task(queue.pop())
        await storage.storing.wait()
        return popping

    async def test_a_message_whose_pop_is_cancelled_is_delivered_later(self):
        for visibility_timeout in (30.0, None):
            storage = SlowStorage()
            queue = ReliableQueue(in_flight=storage, visibility_timeout=visibility_timeout)
            await queue.push(Message(msg_type='test'))
            popping = await self.pop_until_storing(storage, queue)

            popping.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await popping

            self.assertEqual(('test', 1), ((msg := await queue.pop()).type, msg.deliveries))
            self.assertTrue(await queue.ack(msg.id))

    async def test_a_second_cancellation_does_not_lose_the_message(self):
        storage = SlowStorage()
        queue = ReliableQueue(SlowToPutBackQueue(), in_flight=storage)
        await queue.push(Message(msg_type='test'))
        popping = await self.pop_until_storing(storage, queue)

        popping.cancel()
        await asyncio.sleep(0.01)
        popping.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await popping

        self.assertEqual('test', (await queue.pop(timeout=1)).type)

    def test_a_message_popped_while_the_application_shuts_down_is_delivered_later(self):
        inner = SlowToPutBackQueue()

        async def shut_down_while_popping():
            storage = SlowStorage()
            queue = ReliableQueue(inner, in_flight=storage)
            await queue.push(Message(msg_type='test'))
            await self.pop_until_storing(storage, queue)
            # asyncio.run() cancels what is still running

        asyncio.run(shut_down_while_popping())

        self.assertEqual('test', asyncio.run(ReliableQueue(inner).pop()).type)

    def test_a_message_being_put_back_when_the_application_shuts_down_is_delivered_later(self):
        inner = SlowToPutBackQueue()

        async def shut_down_after_a_client_left():
            storage = SlowStorage()
            queue = ReliableQueue(inner, in_flight=storage)
            await queue.push(Message(msg_type='test'))
            popping = await self.pop_until_storing(storage, queue)
            popping.cancel()
            await asyncio.sleep(0.01)  # It is being put back

        asyncio.run(shut_down_after_a_client_left())

        self.assertEqual('test', asyncio.run(ReliableQueue(inner).pop()).type)

    async def test_a_message_that_can_not_be_stored_in_flight_goes_back_to_the_queue(self):
        storage = SlowStorage()
        queue = ReliableQueue(in_flight=storage)
        await queue.push(Message(msg_type='test'))

        storage.down = True
        with self.assertRaises(ConnectionError):
            await queue.pop()
        storage.down = False

        self.assertEqual('test', (await queue.pop()).type)

    async def refuse_to_put_back(self, queue: ReliableQueue, backend: UnreliableBackendQueue, storage: SlowStorage, cancel: bool):
        """Pops a message, that can't be stored in flight at first, while the queue doesn't accept messages."""
        await queue.push(Message(msg_type='test'))
        backend.down = True
        popping = await self.pop_until_storing(storage, queue)
        if cancel:
            popping.cancel()
        with self.assertRaises(asyncio.CancelledError if cancel else ConnectionError):
            await popping
        backend.down = False

    async def test_a_message_that_the_queue_refuses_to_take_back_is_delivered_by_the_next_pop(self):
        for storage, cancel in ((FailsToStoreOnce(), False), (SlowStorage(), True)):
            with self.subTest(cancel=cancel):
                backend = UnreliableBackendQueue()
                queue = ReliableQueue(backend, in_flight=storage)
                await self.refuse_to_put_back(queue, backend, storage, cancel)

                self.assertEqual(('test', 1), ((msg := await queue.pop()).type, msg.deliveries))
                self.assertTrue(await queue.ack(msg.id))
                with self.assertRaises(NoMessagesException):
                    await queue.pop()

    async def test_without_visibility_timeout_a_message_that_the_queue_refuses_to_take_back_can_be_rejected(self):
        for storage, cancel in ((FailsToStoreOnce(), False), (SlowStorage(), True)):
            with self.subTest(cancel=cancel):
                backend = UnreliableBackendQueue()
                queue = ReliableQueue(backend, in_flight=storage, visibility_timeout=None)
                await self.refuse_to_put_back(queue, backend, storage, cancel)

                waiting, = await queue.in_flight()
                self.assertTrue(await queue.nack(waiting.id))

                self.assertEqual(('test', 1), ((msg := await queue.pop()).type, msg.deliveries))

    async def test_a_message_refused_while_it_is_being_rejected_is_not_deleted_with_its_old_delivery(self):
        storage, backend = SlowToDeleteStorage(), UnreliableBackendQueue()
        queue = ReliableQueue(backend, in_flight=storage)
        await queue.push(Message(msg_type='test'))
        msg = await queue.pop()
        rejecting = asyncio.create_task(queue.nack(msg.id))
        await storage.deleting.wait()  # It is in the queue again, and its old delivery is about to be deleted
        popping = asyncio.create_task(queue.pop())
        await asyncio.sleep(0.01)

        backend.down = True
        popping.cancel()
        await asyncio.sleep(0.01)
        storage.go_on.set()
        await rejecting
        with self.assertRaises(asyncio.CancelledError):
            await popping
        backend.down = False

        self.assertEqual((msg.id, 2), ((again := await queue.pop()).id, again.deliveries))

    def test_a_message_that_the_queue_refuses_when_the_application_shuts_down_is_delivered_later(self):
        storage, backend = SlowStorage(), UnreliableBackendQueue()

        async def shut_down_after_a_client_left():
            queue = ReliableQueue(backend, in_flight=storage)
            await queue.push(Message(msg_type='test'))
            popping = await self.pop_until_storing(storage, queue)
            backend.down = True
            popping.cancel()
            await asyncio.sleep(0.01)  # It is being stored as expired

        asyncio.run(shut_down_after_a_client_left())
        backend.down = False

        self.assertEqual('test', asyncio.run(ReliableQueue(backend, in_flight=storage).pop()).type)

    async def test_a_message_that_can_be_neither_stored_nor_put_back_is_logged(self):
        storage, backend = SlowStorage(), UnreliableBackendQueue()
        queue = ReliableQueue(backend, in_flight=storage)
        await queue.push(Message(msg_type='test'))
        storage.down = backend.down = True

        with self.assertLogs('eric_sse', level='ERROR') as logs:
            with self.assertRaises(ConnectionError):
                await queue.pop()

        self.assertIn('lost', logs.output[0])


class SuccessiveEventLoopsTestCase(TestCase):

    def test_a_reliable_queue_can_be_used_from_several_event_loops(self):
        queue = ReliableQueue(visibility_timeout=None)

        async def pop_and_acknowledge_at_the_same_time():
            await queue.push(Message(msg_type='test'))
            msg = await queue.pop(timeout=1)
            return sorted(await asyncio.gather(*[queue.ack(msg.id) for _ in range(3)]))

        for _ in range(2):
            self.assertEqual([False, False, True], asyncio.run(pop_and_acknowledge_at_the_same_time()))
