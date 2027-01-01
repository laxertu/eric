from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.listener import MessageQueueListener
from eric_sse.message import Message
from eric_sse.prefabs import DataProcessingChannel, SSEChannel
from eric_sse.contracts.channel import ChannelContract


class SSEChannelTestCase(ChannelContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel)

    def channel_data(self) -> dict:
        return {'retry_timeout_milliseconds': 10}


class DataProcessingChannelTestCase(ChannelContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(DataProcessingChannel)

    def channel_data(self) -> dict:
        return {'max_workers': 2}


class ChannelWithoutRepositoryTestCase(IsolatedAsyncioTestCase):
    """No Builder here on purpose: the use case is a channel that works in memory on its own."""

    async def test_connections_work_in_memory(self):
        channel = SSEChannel()
        added = channel.add_connection()
        listener = MessageQueueListener()
        registered = channel.register_listener(listener)
        added.listener.start()
        listener.start()

        await channel.broadcast(Message(msg_type='test'))

        self.assertIs(listener, registered.listener)
        self.assertEqual('test', (await channel.wait_next(added.id, 0)).type)
        self.assertEqual('test', (await channel.wait_next(registered.id, 0)).type)
