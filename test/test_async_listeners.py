"""Listeners can await while they handle a message."""
import asyncio
import time
from unittest import IsolatedAsyncioTestCase

from eric_sse.connection import Connection
from eric_sse.contracts.doubles import RecordingListenerErrorHandler
from eric_sse.exception import NoMessagesException
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message, MessageContract
from eric_sse.prefabs import SSEChannel
from eric_sse.queue_patterns import ReliableQueue


class SavesMessages(MessageQueueListener):
    """As a listener that awaits a database: **saving** is set when it starts, and **database** lets it finish."""
    def __init__(self):
        super().__init__()
        self.saving = asyncio.Event()
        self.database = asyncio.Event()
        self.saved: list[str] = []

    async def on_message(self, msg: MessageContract) -> None:
        self.saving.set()
        await self.database.wait()
        self.saved.append(msg.type)


class AsyncListeners(IsolatedAsyncioTestCase):

    def setUp(self):
        self.errors = RecordingListenerErrorHandler()
        self.channel = SSEChannel()
        self.channel.add_listener_error_handler(self.errors)

    async def connect(self, listener: MessageQueueListener, *msg_types: str) -> Connection:
        connection = self.channel.register_listener(listener)
        listener.start()
        for msg_type in msg_types:
            await self.channel.dispatch(connection.id, Message(msg_type=msg_type))
        return connection

    async def test_a_message_is_delivered_after_the_listener_has_handled_it(self):
        listener = SavesMessages()
        connection = await self.connect(listener, 'test')
        delivering = asyncio.create_task(self.channel.wait_next(connection.id, 0))
        await listener.saving.wait()
        self.assertFalse(delivering.done())

        listener.database.set()

        self.assertEqual('test', (await delivering).type)
        self.assertEqual(['test'], listener.saved)

    async def test_a_slow_listener_does_not_block_other_streams(self):
        slow = SavesMessages()
        slow_connection = await self.connect(slow, 'slow')
        other = await self.connect(MessageQueueListener(), 'first', 'second')
        slow_stream, other_stream = [self.channel.message_stream(c.id) for c in (slow_connection, other)]
        waiting = asyncio.create_task(anext(slow_stream))
        await slow.saving.wait()

        received = [(await anext(other_stream))['event'] for _ in range(2)]

        self.assertEqual(['first', 'second'], received)
        self.assertFalse(waiting.done())
        slow.database.set()
        self.assertEqual('slow', (await waiting)['event'])
        for stream in (slow_stream, other_stream):
            await stream.aclose()

    async def test_cancelling_a_delivery_is_not_a_listener_error_and_the_message_is_lost(self):
        listener = SavesMessages()
        connection = await self.connect(listener, 'test')
        await self.cancel_while_handling(listener, connection)

        self.assertEqual([], self.errors.events)
        with self.assertRaises(NoMessagesException):
            await self.channel.wait_next(connection.id, 0)

    async def test_a_reliable_queue_delivers_again_a_message_whose_delivery_was_cancelled(self):
        listener = SavesMessages()
        connection = Connection(listener=listener, queue=ReliableQueue(visibility_timeout=0.01))
        self.channel.register_connection(connection)
        listener.start()
        await self.channel.dispatch(connection.id, Message(msg_type='test'))
        await self.cancel_while_handling(listener, connection)
        listener.database.set()
        await asyncio.sleep(0.02)

        self.assertEqual('test', (await self.channel.wait_next(connection.id, 0)).type)

    async def cancel_while_handling(self, listener: SavesMessages, connection: Connection):
        """As when a client disconnects."""
        delivering = asyncio.create_task(self.channel.wait_next(connection.id, 0))
        await listener.saving.wait()
        delivering.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await delivering


class NotWaiting(IsolatedAsyncioTestCase):

    async def test_with_a_zero_timeout_only_messages_already_queued_are_delivered(self):
        channel = SSEChannel()
        connection = channel.add_connection()
        connection.listener.start()
        await channel.dispatch(connection.id, Message(msg_type='queued'))

        self.assertEqual('queued', (await channel.wait_next(connection.id, 0)).type)

        start = time.monotonic()
        with self.assertRaises(NoMessagesException):
            await channel.wait_next(connection.id, 0)
        self.assertLess(time.monotonic() - start, 0.05)
