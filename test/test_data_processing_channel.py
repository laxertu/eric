import asyncio
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.connection import Connection
from eric_sse.exception import InvalidConnectionException, StoppedListenerException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import DataProcessingChannel, DataProcessingListener
from eric_sse.profiling import ProfiledListener
from eric_sse.queues import InMemoryQueue
from eric_sse.contracts.doubles import RecordingListenerErrorHandler, RecordingQueuingErrorHandler


class FailingOnTypeListener(DataProcessingListener):
    """Fails processing messages of type 'bad'."""
    def process(self, msg: MessageContract) -> None:
        if msg.type == 'bad':
            raise RuntimeError('process failed')


class ReportsItsProcess(DataProcessingListener):
    def process(self, msg: MessageContract) -> None:
        raise RuntimeError(str(os.getpid()))


class SlowToPopQueue(InMemoryQueue):
    """As a queue with a remote backend."""
    async def pop(self, timeout: float = 0) -> MessageContract:
        await asyncio.sleep(0.05)
        return await super().pop(timeout)


class WaitsForPermission(DataProcessingListener):
    """Processes messages, in threads, once **allowed** is set."""
    def __init__(self):
        super().__init__()
        self.allowed = threading.Event()
        self.processed: list[str] = []

    def process(self, msg: MessageContract) -> None:
        self.allowed.wait(2)
        self.processed.append(msg.type)
        if msg.type == 'bad':
            raise RuntimeError('process failed')


class FailingAfterTwoPopsQueue(InMemoryQueue):
    def __init__(self):
        super().__init__()
        self.pops = 0

    async def pop(self, timeout: float = 0) -> MessageContract:
        self.pops += 1
        if self.pops > 2:
            raise RuntimeError('pop failed')
        return await super().pop(timeout)


class DataProcessingChannelTestCase(IsolatedAsyncioTestCase):

    def setUp(self):
        self.queuing_handler = RecordingQueuingErrorHandler()
        self.listener_handler = RecordingListenerErrorHandler()
        self.builder = (
            ChannelRepositoryBuilder(DataProcessingChannel)
            .listeners(FailingOnTypeListener)
            .queuing_error_handler(self.queuing_handler)
            .listener_error_handler(self.listener_handler)
        )

    def create_channel(self) -> DataProcessingChannel:
        return self.builder.build().create({'max_workers': 2})

    @staticmethod
    async def process(channel: DataProcessingChannel, connection_id: str) -> list[str]:
        return sorted([event['event'] async for event in channel.process_queue(connection_id)])

    async def test_processes_every_queued_message(self):
        channel = self.create_channel()
        connection = channel.add_connection()
        for i in range(3):
            await channel.dispatch(connection.id, Message(msg_type=f'test{i}'))
        connection.listener.start()

        self.assertEqual(['test0', 'test1', 'test2'], await self.process(channel, connection.id))

    async def test_a_stopped_listener_can_not_be_processed(self):
        channel = self.create_channel()
        connection = channel.add_connection()
        await channel.dispatch(connection.id, Message(msg_type='test'))

        with self.assertRaises(StoppedListenerException):
            await self.process(channel, connection.id)

    async def test_listener_errors_are_handled_and_processing_goes_on(self):
        channel = self.create_channel()
        connection = channel.add_connection()
        for msg_type in ('good', 'bad', 'other'):
            await channel.dispatch(connection.id, Message(msg_type=msg_type))
        connection.listener.start()

        self.assertEqual(['bad', 'good', 'other'], await self.process(channel, connection.id))
        self.assertEqual([('on_message', connection.id, 'bad', 'process failed')], self.listener_handler.events)

    async def test_queue_errors_are_handled_and_raised_after_popped_messages(self):
        channel = self.builder.queues(FailingAfterTwoPopsQueue).build().create({'max_workers': 2})
        connection = channel.add_connection()
        for i in range(3):
            await channel.dispatch(connection.id, Message(msg_type=f'test{i}'))
        connection.listener.start()

        processed = []
        with self.assertRaises(RuntimeError):
            async for event in channel.process_queue(connection.id):
                processed.append(event['event'])

        self.assertEqual(['test0', 'test1'], sorted(processed))
        self.assertEqual([('pop', connection.id, 'pop failed')], self.queuing_handler.events)

    async def test_when_the_connection_is_replaced_popped_messages_are_yielded_and_no_more_are_taken(self):
        channel = self.create_channel()
        replaced = channel.add_connection()
        for i in range(4):
            await channel.dispatch(replaced.id, Message(msg_type=f'test{i}'))
        replaced.listener.start()
        new_listener = WaitsForPermission()
        new_listener.allowed.set()
        new_listener.start()
        replacement = Connection(new_listener, InMemoryQueue(), replaced.id)

        processed = []
        with self.assertRaises(InvalidConnectionException):
            async for event in channel.process_queue(replaced.id):
                processed.append(event['event'])
                if len(processed) == 1:
                    channel.register_connection(replacement)
                    await channel.dispatch(replaced.id, Message(msg_type='new'))

        self.assertEqual(['test0', 'test1'], sorted(processed))
        self.assertEqual(['test2', 'test3'], [(await replaced.queue.pop()).type for _ in range(2)])
        self.assertEqual(['new'], await self.process(channel, replaced.id))
        self.assertEqual(['new'], new_listener.processed)

    async def test_a_connection_replaced_while_a_message_is_being_popped_delivers_it(self):
        channel = self.builder.queues(SlowToPopQueue).build().create({'max_workers': 2})
        replaced = channel.add_connection()
        await channel.dispatch(replaced.id, Message(msg_type='old'))
        replaced.listener.start()
        replacement = Connection(FailingOnTypeListener(), InMemoryQueue(), replaced.id)
        replacement.listener.start()
        await replacement.queue.push(Message(msg_type='new'))
        asyncio.get_running_loop().call_later(0.01, channel.register_connection, replacement)

        processed = []
        with self.assertRaises(InvalidConnectionException):
            async for event in channel.process_queue(replaced.id):
                processed.append(event['event'])

        self.assertEqual(['old'], processed)
        self.assertEqual('new', (await replacement.queue.pop()).type)

    async def test_processing_goes_on_when_the_same_connection_is_registered_again(self):
        channel = self.create_channel()
        connection = channel.add_connection()
        for _ in range(4):
            await channel.dispatch(connection.id, Message(msg_type='test'))
        connection.listener.start()

        received = 0
        async for _ in channel.process_queue(connection.id):
            received += 1
            channel.register_connection(connection)

        self.assertEqual(4, received)

    async def test_a_listener_that_can_not_process_is_refused_and_messages_stay_queued(self):
        class HandlesInOnMessage(MessageQueueListener):
            async def on_message(self, msg: MessageContract) -> None:
                pass

        for listener in (HandlesInOnMessage(), ProfiledListener(HandlesInOnMessage())):
            channel = self.create_channel()
            connection = channel.register_listener(listener)
            await channel.dispatch(connection.id, Message(msg_type='test'))
            listener.start()

            with self.assertRaisesRegex(TypeError, 'HandlesInOnMessage can not process messages'):
                await self.process(channel, connection.id)

            self.assertEqual('test', (await connection.queue.pop()).type)

    async def test_messages_can_be_processed_in_other_processes(self):
        channel = self.builder.listeners(ReportsItsProcess).build().create(
            {'max_workers': 2, 'executor_class': ProcessPoolExecutor}
        )
        connection = channel.add_connection()
        await channel.dispatch(connection.id, Message(msg_type='test'))
        connection.listener.start()

        self.assertEqual(['test'], await self.process(channel, connection.id))

        (_, _, _, process_id), = self.listener_handler.events
        self.assertNotEqual(os.getpid(), int(process_id))

    async def test_processed_messages_are_profiled(self):
        listener = ProfiledListener(FailingOnTypeListener())
        channel = self.create_channel()
        connection = channel.register_listener(listener)
        for msg_type in ('good', 'bad'):
            await channel.dispatch(connection.id, Message(msg_type=msg_type))
        listener.start()

        await self.process(channel, connection.id)

        self.assertEqual((2, 0), (listener.process_stats.calls, listener.on_message_stats.calls))
        self.assertEqual(1, len(self.listener_handler.events))

    async def test_profiled_listeners_can_process_in_other_processes(self):
        channel = self.builder.listeners(lambda: ProfiledListener(ReportsItsProcess())).build().create(
            {'max_workers': 1, 'executor_class': ProcessPoolExecutor}
        )
        connection = channel.add_connection()
        await channel.dispatch(connection.id, Message(msg_type='test'))
        connection.listener.start()

        await self.process(channel, connection.id)

        (_, _, _, process_id), = self.listener_handler.events
        self.assertNotEqual(os.getpid(), int(process_id))

    async def test_popping_from_a_slow_queue_does_not_block_the_event_loop(self):
        channel = self.builder.queues(SlowToPopQueue).build().create({'max_workers': 2})
        connection = channel.add_connection()
        await channel.dispatch(connection.id, Message(msg_type='test'))
        connection.listener.start()
        processing = asyncio.create_task(self.process(channel, connection.id))
        ticks = 0

        while not processing.done():
            await asyncio.sleep(0.01)
            ticks += 1

        self.assertGreater(ticks, 3)
        self.assertEqual(['test'], await processing)

    async def test_results_arrive_while_the_producer_goes_on(self):
        channel = self.create_channel()
        connection = channel.add_connection()
        connection.listener.start()
        for _ in range(3):  # One more than what is processed at a time, so the queue is never found empty
            await channel.dispatch(connection.id, Message(msg_type='test'))
        received = 0

        async for _ in channel.process_queue(connection.id):
            received += 1
            if received == 20:
                break
            await channel.dispatch(connection.id, Message(msg_type='test'))

        self.assertEqual(20, received)

    async def test_when_the_consumer_stops_early_the_loop_is_not_blocked_and_other_messages_stay_queued(self):
        listener = WaitsForPermission()
        channel = self.create_channel()
        connection = channel.register_listener(listener)
        listener.start()
        for msg_type in ('first', 'bad', 'queued', 'queued too'):
            await channel.dispatch(connection.id, Message(msg_type=msg_type))
        consuming = asyncio.create_task(self.process(channel, connection.id))
        await asyncio.sleep(0.05)
        start = time.monotonic()

        consuming.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await consuming

        self.assertLess(time.monotonic() - start, 1)  # The two being processed are still waiting
        self.assertEqual(['queued', 'queued too'], [(await connection.queue.pop()).type for _ in range(2)])
        listener.allowed.set()
        await asyncio.sleep(0.05)
        self.assertCountEqual(['first', 'bad'], listener.processed)
        self.assertEqual(['bad'], [event[2] for event in self.listener_handler.events])
