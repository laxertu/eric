import pickle
from unittest import IsolatedAsyncioTestCase

from eric_sse.connection import Connection
from eric_sse.contracts.doubles import RecordingListenerErrorHandler
from eric_sse.exception import NoMessagesException
from eric_sse.message import MessageContract, Message, SignedMessage
from eric_sse.prefabs import SimpleDistributedApplicationChannel, SimpleDistributedApplicationListener, DataProcessingChannel, \
    DataProcessingListener
from eric_sse.queues import InMemoryQueue

from test.test_handlers import ListQueue, PicklingStorage


def hello_response(m: MessageContract) -> list[Message]:
    return [
        Message(msg_type='hello_ack', msg_payload=f'{m.payload}!'),
        Message(msg_type='stop')
    ]

def hello_ack_response(m: MessageContract) -> list[Message]:
    return [
        Message(msg_type='stop')
    ]


class DistributedListenerTestCase(IsolatedAsyncioTestCase):

    @staticmethod
    async def create_listener(ch: SimpleDistributedApplicationChannel):
        l = SimpleDistributedApplicationListener()
        l.set_action('hello', hello_response)
        l.set_action('hello_ack', hello_ack_response)
        l.start()
        return ch.register_listener(l)


    async def test_application(self):
        ssc = SimpleDistributedApplicationChannel()

        alice = await DistributedListenerTestCase.create_listener(ssc)
        bob = await DistributedListenerTestCase.create_listener(ssc)


        # Bob says hello to Alice
        await bob.listener.dispatch_to(alice.id, Message(msg_type='hello', msg_payload='hello!'))

        # Alice will stop after having answered to Bob
        await bob.listener.dispatch_to(alice.id, Message(msg_type='stop'))

        types = [m['event'] async for m in ssc.message_stream(alice.id)]
        self.assertEqual(['hello', 'stop'], types)

        types = [m['event'] async for m in ssc.message_stream(bob.id)]
        self.assertEqual(['hello_ack', 'stop'], types)

    async def test_dispatch_to_keeps_the_message_id(self):
        channel = SimpleDistributedApplicationChannel()
        alice = await self.create_listener(channel)
        bob = await self.create_listener(channel)

        await bob.listener.dispatch_to(alice.id, Message(msg_type='hello', msg_id='order-1'))

        self.assertEqual('order-1', (await channel.wait_next(alice.id, 0)).id)


class SetActionTestCase(IsolatedAsyncioTestCase):
    async def test_internal_actions_cannot_be_overridden(self):
        listener = SimpleDistributedApplicationListener()
        for name in ('start', 'stop'):
            with self.assertRaises(KeyError):
                listener.set_action(name, hello_response)


class ActionErrorsTestCase(IsolatedAsyncioTestCase):

    def setUp(self):
        self.errors = RecordingListenerErrorHandler()
        self.channel = SimpleDistributedApplicationChannel()
        self.channel.add_listener_error_handler(self.errors)
        self.listener = SimpleDistributedApplicationListener()
        self.connection = self.channel.register_listener(self.listener)
        self.listener.start()

    async def deliver(self, msg_type: str):
        await self.listener.dispatch_to(self.connection.id, Message(msg_type=msg_type, msg_payload={}))
        await self.channel.wait_next(self.connection.id, 0)

    async def test_key_error_raised_by_an_action_reaches_error_handlers(self):
        self.listener.set_action('order', lambda m: [Message(msg_type='ack', msg_payload=m.payload['order_id'])])

        await self.deliver('order')

        self.assertEqual([('on_message', self.connection.id, 'order', "'order_id'")], self.errors.events)

    async def test_key_error_raised_while_an_action_produces_responses_reaches_error_handlers(self):
        def order_response(m: MessageContract):
            yield Message(msg_type='ack', msg_payload=m.payload['order_id'])

        self.listener.set_action('order', order_response)

        await self.deliver('order')

        self.assertEqual([('on_message', self.connection.id, 'order', "'order_id'")], self.errors.events)

    async def test_unknown_action_is_ignored(self):
        await self.deliver('unknown')

        self.assertEqual([], self.errors.events)
        self.assertTrue(self.listener.is_running())


class ReplacedSenderTestCase(IsolatedAsyncioTestCase):
    """The sender's connection changes while it is being answered, e.g. because its client connects again"""

    def setUp(self):
        self.errors = RecordingListenerErrorHandler()
        self.channel = SimpleDistributedApplicationChannel()
        self.channel.add_listener_error_handler(self.errors)
        self.while_answering = lambda: None
        self.sender = self.connect(SimpleDistributedApplicationListener())

    def connect(self, listener: SimpleDistributedApplicationListener, connection_id: str | None = None) -> Connection:
        test = self

        class SlowQueue(InMemoryQueue):
            async def push(self, message):
                await super().push(message)
                test.while_answering()

        connection = Connection(listener, SlowQueue(), connection_id)
        self.channel.register_connection(connection)
        listener.start()
        return connection

    async def ask(self, listener: SimpleDistributedApplicationListener, sender_id: str | None = None) -> str:
        """Returns the id of the connection that answered"""
        listener.set_action('ask', lambda m: [Message(msg_type='first'), Message(msg_type='second')])
        answering = self.connect(listener)
        await answering.queue.push(SignedMessage(sender_id or self.sender.id, 'ask', {}))
        self.while_answering = self.replace_sender
        await self.channel.wait_next(answering.id, 0)
        return answering.id

    def replace_sender(self):
        self.while_answering = lambda: None
        self.new = self.connect(SimpleDistributedApplicationListener(), self.sender.id)

    async def received(self, connection: Connection) -> list[str]:
        types = []
        while True:
            try:
                types.append((await connection.queue.pop()).type)
            except NoMessagesException:
                return types

    async def test_the_new_connection_does_not_get_the_remaining_responses(self):
        answering_id = await self.ask(SimpleDistributedApplicationListener())

        self.assertEqual(['first'], await self.received(self.sender))
        self.assertEqual([], await self.received(self.new))
        self.assertEqual(
            [('on_message', answering_id, 'ask', f'Invalid connection {self.sender.id}')], self.errors.events
        )

    async def test_listeners_can_answer_senders_that_are_not_in_the_channel(self):
        sent = []

        class RemoteListener(SimpleDistributedApplicationListener):
            async def dispatch_to(self, receiver_id, msg):
                sent.append((receiver_id, msg.type))

        await self.ask(RemoteListener(), sender_id='in another server')

        self.assertEqual([('in another server', 'first'), ('in another server', 'second')], sent)
        self.assertEqual([], self.errors.events)


class IgnoringListener(DataProcessingListener):
    def process(self, msg: MessageContract) -> None:
        pass


class DataProcessingChannelTestCase(IsolatedAsyncioTestCase):
    async def test_channel(self):
        channel = DataProcessingChannel(stream_delay_seconds=0, max_workers=2)
        listener = IgnoringListener()
        connection = channel.register_listener(listener)

        await channel.dispatch(connection.id, Message(msg_type='test1'))
        await channel.dispatch(connection.id, Message(msg_type='test2'))
        await channel.dispatch(connection.id, Message(msg_type='test3'))

        listener.start()
        types = {m['event'] async for m in channel.process_queue(connection.id)}
        self.assertEqual({'test1', 'test2', 'test3'}, types)


class ListenerChannelTestCase(IsolatedAsyncioTestCase):

    async def test_dispatch_without_channel_raises_a_clear_error(self):
        from eric_sse.exception import InvalidChannelException
        with self.assertRaises(InvalidChannelException):
            await SimpleDistributedApplicationListener().dispatch_to('receiver', Message(msg_type='hello'))

    async def test_channel_is_set_on_created_and_loaded_listeners(self):
        from eric_sse.builder import ChannelRepositoryBuilder
        repository = (
            ChannelRepositoryBuilder(SimpleDistributedApplicationChannel)
            .listeners(SimpleDistributedApplicationListener)
            .build()
        )
        channel = repository.create({})
        alice = channel.add_connection()
        bob = channel.add_connection()
        await repository.persist(channel)

        loaded = await repository.load_one(channel.id)
        loaded_alice = loaded.get_connection(alice.id).listener
        loaded_alice.set_action('hello', hello_response)
        loaded_bob = loaded.get_connection(bob.id).listener
        await loaded_bob.dispatch_to(alice.id, Message(msg_type='hello', msg_payload='hi'))
        await loaded_bob.dispatch_to(alice.id, Message(msg_type='stop'))

        types = [m['event'] async for m in loaded.message_stream(alice.id)]
        self.assertEqual(['hello', 'stop'], types)
        # Alice answered through the loaded channel
        self.assertEqual("hello_ack", (await loaded.get_connection(bob.id).queue.pop()).type)


class SerialisedListenerTestCase(IsolatedAsyncioTestCase):
    """Listeners persisted by storages that serialise values, e.g. with pickle."""

    async def test_loaded_listeners_keep_their_actions_and_answer_through_the_loaded_channel(self):
        from eric_sse.builder import ChannelRepositoryBuilder
        repository = (
            ChannelRepositoryBuilder(SimpleDistributedApplicationChannel, PicklingStorage())
            .listeners(SimpleDistributedApplicationListener)
            .queues(lambda: ListQueue())  # The channel can't be pickled, as its factories can't
            .build()
        )
        channel = repository.create({})
        alice, bob = channel.add_connection(), channel.add_connection()
        alice.listener.set_action('hello', hello_response)
        alice.listener.start()

        await repository.persist(channel)
        loaded = await repository.load_one(channel.id)
        await loaded.get_connection(bob.id).listener.dispatch_to(alice.id, Message(msg_type='hello', msg_payload='hi'))
        await loaded.wait_next(alice.id, 0)

        answer = await loaded.get_connection(bob.id).queue.pop()
        self.assertEqual(('hello_ack', 'hi!', alice.id), (answer.type, answer.payload, answer.sender_id))

    async def test_serialised_listener_does_not_include_its_channel(self):
        from eric_sse.exception import InvalidChannelException
        channel = SimpleDistributedApplicationChannel()
        listener = SimpleDistributedApplicationListener()
        before = len(pickle.dumps(listener))
        channel.register_connection(Connection(listener=listener, queue=ListQueue()))

        serialised = pickle.dumps(listener)

        self.assertEqual(before, len(serialised))
        with self.assertRaises(InvalidChannelException):
            await pickle.loads(serialised).dispatch_to('receiver', Message(msg_type='hello'))


class DistributedListenerOnAnyChannelTestCase(IsolatedAsyncioTestCase):

    async def test_works_on_a_plain_sse_channel(self):
        from eric_sse.prefabs import SSEChannel
        channel = SSEChannel()
        alice, bob = SimpleDistributedApplicationListener(), SimpleDistributedApplicationListener()
        alice_connection = channel.register_listener(alice)
        bob_connection = channel.register_listener(bob)
        bob.start()

        await alice.dispatch_to(bob_connection.id, Message(msg_type='hello'))

        received = await channel.wait_next(bob_connection.id, 0)
        self.assertEqual(('hello', alice_connection.id), (received.type, received.sender_id))
