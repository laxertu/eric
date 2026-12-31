from unittest import IsolatedAsyncioTestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.prefabs import SSEChannel
from eric_sse.repository import InMemoryStorage
from eric_sse.contracts.repository import ChannelRepositoryContract


class InMemoryStorageTestCase(ChannelRepositoryContract, IsolatedAsyncioTestCase):
    def create_builder(self) -> ChannelRepositoryBuilder:
        return ChannelRepositoryBuilder(SSEChannel, InMemoryStorage())

    def channel_data(self) -> dict:
        return {'stream_delay_seconds': 1, 'retry_timeout_milliseconds': 10}
