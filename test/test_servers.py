import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.clients import SocketClient
from eric_sse.exception import InvalidChannelException, InvalidConnectionException, NoMessagesException
from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel
from eric_sse.queues import InMemoryQueue
from eric_sse.servers import SocketServer, ChannelContainer


def create_channel() -> SSEChannel:
    return ChannelRepositoryBuilder(SSEChannel).build().create({})


class ChannelContainerTestCase(TestCase):

    def test_unknown_channels_can_be_neither_fetched_nor_removed(self):
        sut = ChannelContainer()

        with self.assertRaises(InvalidChannelException):
            sut.get('unknown')
        with self.assertRaises(InvalidChannelException):
            sut.rm('unknown')

    def test_registered_channels_can_be_fetched_and_listed(self):
        sut = ChannelContainer()
        channel = create_channel()

        sut.register(channel)

        self.assertIs(channel, sut.get(channel.id))
        self.assertEqual([channel.id], list(sut.get_all_ids()))

    def test_a_channel_cannot_be_registered_twice(self):
        sut = ChannelContainer()
        channel = create_channel()
        sut.register(channel)

        with self.assertRaises(InvalidChannelException):
            sut.register(channel)

    def test_registering_many_channels_skips_the_ones_already_registered(self):
        sut = ChannelContainer()
        registered, new = create_channel(), create_channel()
        sut.register(registered)

        sut.register_iterable([registered, new])

        self.assertCountEqual([registered.id, new.id], sut.get_all_ids())


class SocketServerTestCase(IsolatedAsyncioTestCase):
    """Commands sent through a real socket, on channels built by a repository."""

    async def asyncSetUp(self):
        # A socket per test, so that test runs can overlap
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.socket_path = str(Path(directory.name) / 'server.sock')
        self.channel = create_channel()
        self.server = await self._start_server(self.channel)
        self.client = SocketClient(self.socket_path)

    async def _start_server(self, *channels: SSEChannel, **kwargs) -> SocketServer:
        container = ChannelContainer()
        container.register_iterable(channels)
        server = SocketServer(self.socket_path, channels=container, **kwargs)
        self.server_task = asyncio.create_task(server.main())
        while not Path(self.socket_path).exists():
            await asyncio.sleep(0)
        return server

    async def asyncTearDown(self):
        await asyncio.wait_for(self.server.shutdown(), timeout=2)
        await self.server_task

    def _subscribe(self):
        connection = self.channel.add_connection()
        connection.listener.start()
        return connection

    async def test_created_channel_accepts_connections(self):
        channel_id = await self.client.create_channel()

        connection_id = await self.client.register(channel_id)

        self.assertEqual(connection_id, self.server.cc.get(channel_id).get_connection(connection_id).id)

    async def test_broadcast_reaches_every_connection(self):
        first, second = self._subscribe(), self._subscribe()

        response = await self.client.broadcast_message(self.channel.id, message_type='txt', payload='Hi there!')

        self.assertEqual(SocketServer.ACK, response)
        for connection in (first, second):
            message = await self.channel.wait_next(connection.id, 0)
            self.assertEqual(('txt', 'Hi there!'), (message.type, message.payload))

    async def test_dispatch_reaches_only_the_receiver(self):
        receiver, other = self._subscribe(), self._subscribe()

        response = await self.client.dispatch(self.channel.id, receiver.id, message_type='txt', payload={'a': 1})

        self.assertEqual(SocketServer.ACK, response)
        self.assertEqual({'a': 1}, (await self.channel.wait_next(receiver.id, 0)).payload)
        with self.assertRaises(NoMessagesException):
            await self.channel.wait_next(other.id, 0)

    async def test_message_id_is_optional_and_reaches_the_receiver(self):
        connection = self._subscribe()

        await self.client.dispatch(self.channel.id, connection.id, message_type='txt', payload={}, message_id='1')
        await self.client.broadcast_message(self.channel.id, message_type='txt', payload={}, message_id='2')
        await self.client.dispatch(self.channel.id, connection.id, message_type='txt', payload={})
        await self.client.send_payload({'v': 'd', 'c': self.channel.id, 'r': connection.id, 't': 'txt'})

        self.assertEqual(['1', '2', None, None], [(await self.channel.wait_next(connection.id, 0)).id for _ in range(4)])

    async def test_removed_connection_no_longer_receives_messages(self):
        connection_id = await self.client.register(self.channel.id)

        response = await self.client.remove_connection(self.channel.id, connection_id)

        self.assertEqual(SocketServer.ACK, response)
        with self.assertRaises(InvalidConnectionException):
            self.channel.get_connection(connection_id)
        error = await self.client.dispatch(self.channel.id, connection_id, message_type='txt', payload={})
        self.assertIn('InvalidConnectionException', error)

    async def test_removed_channel_no_longer_accepts_commands(self):
        response = await self.client.remove_channel(self.channel.id)

        self.assertEqual(SocketServer.ACK, response)
        error = await self.client.broadcast_message(self.channel.id, message_type='txt', payload={})
        self.assertIn('InvalidChannelException', error)

    async def test_commands_on_unknown_channels_get_an_error(self):
        error = await self.client.register('unknown')

        self.assertIn('InvalidChannelException', error)

    async def test_client_receives_messages_of_its_connection_as_a_stream(self):
        self.channel.wait_timeout_seconds = 0.01
        connection = self.channel.add_connection()
        await self.channel.dispatch(connection.id, Message(msg_type='txt', msg_payload='Hi there!'))

        events = []

        async def consume():
            async for line in self.client.stream(self.channel.id, connection.id):
                if line:
                    events.append(json.loads(line))
                    connection.listener.stop()

        await asyncio.wait_for(consume(), timeout=2)

        self.assertEqual([('txt', 'Hi there!')], [(event['event'], event['data']) for event in events])

    async def test_channels_are_created_by_the_given_factory(self):
        await self._restart_server(channel_factory=lambda: ChannelRepositoryBuilder(SSEChannel).build().create(
            {'retry_timeout_milliseconds': 7}
        ))

        channel_id = await self.client.create_channel()

        self.assertEqual(7, self.server.cc.get(channel_id).to_dict()['retry_timeout_milliseconds'])

    async def test_servers_do_not_share_channels(self):
        await self._restart_server()

        error = await self.client.register(self.channel.id)

        self.assertIn('InvalidChannelException', error)

    async def test_shutdown_after_commands_removes_the_socket_and_ends_main(self):
        await self.client.register(self.channel.id)

        await asyncio.wait_for(self.server.shutdown(), timeout=2)

        self.assertFalse(Path(self.socket_path).exists())
        await asyncio.wait_for(self.server_task, timeout=2)

    async def test_shutdown_ends_open_streams(self):
        connection = self.channel.add_connection()
        await self.channel.dispatch(connection.id, Message(msg_type='txt', msg_payload='Hi there!'))
        stream = self.client.stream(self.channel.id, connection.id)
        self.assertEqual('txt', json.loads(await anext(stream))['event'])  # The stream is open

        await asyncio.wait_for(self.server.shutdown(), timeout=2)

        remaining = await asyncio.wait_for(self._drain(stream), timeout=2)
        self.assertEqual([], [line for line in remaining if line])

    async def test_messages_stay_queued_after_the_client_of_a_stream_leaves(self):
        connection = self.channel.add_connection()
        await self.channel.dispatch(connection.id, Message(msg_type='received'))
        stream = self.client.stream(self.channel.id, connection.id)
        await anext(stream)
        await stream.aclose()

        for i in range(5):
            await self.channel.dispatch(connection.id, Message(msg_type=str(i)))
        await asyncio.sleep(0.1)

        # The first one was on its way when the server noticed
        self.assertEqual(['1', '2', '3', '4'], await self._queued(connection))

    async def test_connection_of_a_watching_client_is_removed_after_it_leaves(self):
        reader, writer = await self._open_stream({'v': 'w', 'c': self.channel.id})
        await asyncio.sleep(0.05)
        self.assertEqual(1, len(list(self.channel.get_connections())))
        writer.close()
        await writer.wait_closed()

        await self.channel.broadcast(Message(msg_type='txt'))
        await asyncio.sleep(0.1)

        self.assertEqual([], list(self.channel.get_connections()))

    async def test_messages_wait_in_the_queue_for_a_client_that_does_not_read(self):
        connection, writer = await self._stream_without_reading(messages=200)

        self.assertGreater(len(await self._queued(connection)), 100)
        writer.close()

    async def test_shutdown_does_not_wait_for_a_client_that_does_not_read(self):
        _, writer = await self._stream_without_reading(messages=200)

        await asyncio.wait_for(self.server.shutdown(), timeout=2)

        writer.close()

    async def test_connection_error_of_a_queue_is_reported_to_the_client(self):
        class UnreachableQueue(InMemoryQueue):
            async def push(self, message):
                raise ConnectionError('backend down')

        channel = ChannelRepositoryBuilder(SSEChannel).queues(UnreachableQueue).build().create({})
        self.server.cc.register(channel)

        response = await self.client.dispatch(channel.id, channel.add_connection().id, message_type='txt', payload={})

        self.assertIn('backend down', response)

    async def _open_stream(self, command: dict):
        reader, writer = await asyncio.open_unix_connection(self.socket_path)
        writer.write(json.dumps(command).encode())
        writer.write_eof()
        return reader, writer

    async def _stream_without_reading(self, messages: int):
        """10 MB for 200 messages: much more than sockets and streams buffer."""
        connection = self.channel.add_connection()
        for _ in range(messages):
            await self.channel.dispatch(connection.id, Message(msg_type='txt', msg_payload='x' * 50_000))
        _, writer = await self._open_stream({'v': 'l', 'c': self.channel.id, 'r': connection.id})
        await asyncio.sleep(0.3)
        return connection, writer

    @staticmethod
    async def _queued(connection) -> list[str]:
        types = []
        while True:
            try:
                types.append((await connection.queue.pop()).type)
            except NoMessagesException:
                return types

    @staticmethod
    async def _drain(stream) -> list[str]:
        return [line async for line in stream]

    async def _restart_server(self, **kwargs):
        """Replaces the server of setUp with one without channels, built with **kwargs**."""
        await self.server.shutdown()
        await self.server_task
        self.server = await self._start_server(**kwargs)
