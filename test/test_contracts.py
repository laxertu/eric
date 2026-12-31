"""Contracts are used by other projects to test their own queues, storages and channels."""
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.contracts.channel import ChannelContract
from eric_sse.contracts.error_handling import ChannelErrorHandlingContract
from eric_sse.contracts.queue import QueueContract
from eric_sse.contracts.reliable_queue import ReliableQueueContract
from eric_sse.contracts.repository import ChannelRepositoryContract


class MixingContracts(TestCase):

    def test_a_test_case_that_would_not_run_async_tests_is_refused(self):
        for contract in (
            ChannelContract, ChannelErrorHandlingContract, QueueContract, ReliableQueueContract, ChannelRepositoryContract
        ):
            with self.subTest(contract=contract.__name__):
                with self.assertRaisesRegex(TypeError, 'MyTestCase must extend IsolatedAsyncioTestCase'):
                    type('MyTestCase', (contract, TestCase), {})

                type('MyTestCase', (contract, IsolatedAsyncioTestCase), {})

    def test_contracts_can_be_extended_before_mixing_them(self):
        class MyContract(QueueContract):
            pass

        with self.assertRaises(TypeError):
            type('MyTestCase', (MyContract, TestCase), {})
