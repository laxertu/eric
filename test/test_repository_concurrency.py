"""Repository operations wait for the storage, so they can overlap: those on the same channel take turns."""
import asyncio
import gc
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.exception import ItemNotFound
from eric_sse.prefabs import SSEChannel
from eric_sse.repository import ChannelRepository, InMemoryStorage


class UnevenStorage(InMemoryStorage):
    """As a remote storage: writes take longer than deletions, and reads something in between."""
    async def fetch_by_prefix(self, prefix):
        found = await super().fetch_by_prefix(prefix)
        await asyncio.sleep(0.002)
        return found

    async def upsert(self, key, value):
        await asyncio.sleep(0.005)
        await super().upsert(key, value)

    async def delete(self, key):
        await asyncio.sleep(0.001)
        await super().delete(key)


class StorageStuckOnOneKey(InMemoryStorage):
    """Writes to **stuck_key** wait for **released**."""
    def __init__(self, stuck_key: str):
        super().__init__()
        self.stuck_key = stuck_key
        self.stuck = asyncio.Event()
        self.released = asyncio.Event()

    async def upsert(self, key, value):
        if key == self.stuck_key:
            self.stuck.set()
            await self.released.wait()
        await super().upsert(key, value)


class InterruptedStorage(InMemoryStorage):
    """Once **writes_left** is set, it accepts that many writes. The next one fails, or waits forever if **hangs** is set."""
    def __init__(self, hangs: bool):
        super().__init__()
        self.hangs = hangs
        self.writes_left: int | None = None
        self.interrupted = asyncio.Event()

    async def upsert(self, key, value):
        if self.writes_left == 0:
            self.interrupted.set()
            if self.hangs:
                await asyncio.Event().wait()
            raise ConnectionError('backend down')
        if self.writes_left is not None:
            self.writes_left -= 1
        await super().upsert(key, value)


def create_repository(storage) -> ChannelRepository[SSEChannel]:
    return ChannelRepositoryBuilder(SSEChannel, storage).build()


class OverlappingOperations(IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.storage = UnevenStorage()
        self.repository = create_repository(self.storage)
        self.channel = self.repository.create({})
        for _ in range(3):
            self.channel.add_connection()

    async def test_a_channel_deleted_while_being_persisted_leaves_nothing_in_the_storage(self):
        await asyncio.gather(self.repository.persist(self.channel), self.repository.delete(self.channel.id))

        self.assertEqual({}, self.storage.items)

    async def test_a_channel_persisted_while_being_deleted_is_stored_with_all_its_connections(self):
        await self.repository.persist(self.channel)

        await asyncio.gather(self.repository.delete(self.channel.id), self.repository.persist(self.channel))

        self.assertEqual(3, len((await self.repository.load_one(self.channel.id)).get_connections()))
        self.assertEqual(1 + 3 * 3, len(self.storage.items))

    async def test_a_channel_loaded_while_it_changes_is_loaded_before_or_after_never_in_between(self):
        await self.repository.persist(self.channel)

        before, _, after, _, nothing = await asyncio.gather(
            self.repository.load_one(self.channel.id),
            self.persist_with_another_connection(),
            self.repository.load_one(self.channel.id),
            self.repository.delete(self.channel.id),
            self.repository.load_one(self.channel.id),
            return_exceptions=True
        )

        self.assertEqual([3, 4], [len(channel.get_connections()) for channel in (before, after)])
        self.assertIsInstance(nothing, ItemNotFound)

    async def persist_with_another_connection(self):
        self.channel.add_connection()
        await self.repository.persist(self.channel)

    async def test_channels_deleted_while_all_are_loaded_are_left_out(self):
        await self.repository.persist(self.channel)
        kept = self.repository.create({})
        await self.repository.persist(kept)

        deleting = asyncio.create_task(self.repository.delete(self.channel.id))
        await asyncio.sleep(0)
        loaded = await self.repository.load_all()
        await deleting

        self.assertEqual([kept.id], [channel.id for channel in loaded])

    async def test_connections_added_while_persisting_do_not_break_it(self):
        persisting = asyncio.create_task(self.repository.persist(self.channel))
        await asyncio.sleep(0.01)
        self.channel.add_connection()
        await persisting

        self.assertEqual(3, len((await self.repository.load_one(self.channel.id)).get_connections()))

    async def test_a_slow_storage_does_not_block_the_event_loop(self):
        persisting = asyncio.create_task(self.repository.persist(self.channel))
        ticks = 0
        while not persisting.done():
            await asyncio.sleep(0.001)
            ticks += 1

        self.assertGreater(ticks, 5)


class InterruptedPersist(IsolatedAsyncioTestCase):
    """A new connection is being stored when the storage fails, or the operation is cancelled."""

    # Whether it is cancelled, and how many of the three writes of the new connection are done before
    INTERRUPTIONS = [(cancelled, written) for cancelled in (False, True) for written in range(3)]

    async def interrupt(self, cancelled: bool, written: int):
        self.storage = InterruptedStorage(hangs=cancelled)
        self.repository = create_repository(self.storage)
        self.channel = self.repository.create({})
        self.stored = self.channel.add_connection()
        await self.repository.persist(self.channel)
        self.channel.add_connection()
        self.storage.writes_left = len(self.storage.items) + written  # What is already stored is written again first

        persisting = asyncio.create_task(self.repository.persist(self.channel))
        await self.storage.interrupted.wait()
        if cancelled:
            persisting.cancel()
        with self.assertRaises(asyncio.CancelledError if cancelled else ConnectionError):
            await persisting
        self.storage.writes_left = None

    async def test_deleting_the_channel_leaves_nothing_in_the_storage(self):
        for cancelled, written in self.INTERRUPTIONS:
            with self.subTest(cancelled=cancelled, written=written):
                await self.interrupt(cancelled, written)

                await self.repository.delete(self.channel.id)

                self.assertEqual({}, self.storage.items)

    async def test_the_channel_is_loaded_without_the_incomplete_connection(self):
        for cancelled, written in self.INTERRUPTIONS:
            with self.subTest(cancelled=cancelled, written=written):
                await self.interrupt(cancelled, written)

                loaded = await self.repository.load_one(self.channel.id)

                self.assertEqual([self.stored.id], [connection.id for connection in loaded.get_connections()])

    async def test_persisting_again_completes_it(self):
        for cancelled, written in self.INTERRUPTIONS:
            with self.subTest(cancelled=cancelled, written=written):
                await self.interrupt(cancelled, written)

                await self.repository.persist(self.channel)

                loaded = await self.repository.load_one(self.channel.id)
                self.assertCountEqual(
                    [connection.id for connection in self.channel.get_connections()],
                    [connection.id for connection in loaded.get_connections()]
                )


class CustomChannels(IsolatedAsyncioTestCase):

    async def test_connections_of_a_channel_that_returns_an_iterator_stay_stored(self):
        class Channel(SSEChannel):
            def get_connections(self):
                return iter(super().get_connections())

        repository = ChannelRepositoryBuilder(Channel).build()
        channel = repository.create({})
        connection = channel.add_connection()

        for _ in range(2):
            await repository.persist(channel)

        self.assertEqual([connection.id], await repository.connections_repository.load_ids(channel.id))


class IndependentChannels(IsolatedAsyncioTestCase):

    async def test_a_channel_does_not_wait_for_another_one(self):
        storage = StorageStuckOnOneKey('channel:stuck')
        repository = create_repository(storage)
        persisting = asyncio.create_task(repository.persist(repository.create({'channel_id': 'stuck'})))
        await storage.stuck.wait()

        async def use_another_channel():
            channel = repository.create({'channel_id': 'other'})
            await repository.persist(channel)
            await repository.load_one('other')
            await repository.delete('other')

        await asyncio.wait_for(use_another_channel(), timeout=1)

        self.assertFalse(persisting.done())
        storage.released.set()
        await persisting

    async def test_a_cancelled_operation_does_not_keep_others_waiting(self):
        storage = StorageStuckOnOneKey('channel:stuck')
        repository = create_repository(storage)
        persisting = asyncio.create_task(repository.persist(repository.create({'channel_id': 'stuck'})))
        await storage.stuck.wait()
        deleting = asyncio.create_task(repository.delete('stuck'))
        await asyncio.sleep(0)

        persisting.cancel()

        await asyncio.wait_for(deleting, timeout=1)
        self.assertEqual({}, storage.items)


class LongRunningApplications(TestCase):

    def test_a_repository_can_be_used_from_several_event_loops(self):
        repository = create_repository(UnevenStorage())
        channel = repository.create({})

        async def overlap():
            await asyncio.gather(*[repository.persist(channel) for _ in range(3)], repository.load_all())

        for _ in range(2):
            asyncio.run(overlap())

    def test_a_cancelled_operation_that_is_remembered_does_not_break_the_next_event_loop(self):
        repository = create_repository(UnevenStorage())
        channel = repository.create({})
        remembered = []

        async def cancel_while_waiting():
            persisting = [asyncio.create_task(repository.persist(channel)) for _ in range(2)]
            await asyncio.sleep(0.002)
            persisting[1].cancel()
            remembered.extend(persisting)
            await asyncio.wait(persisting)

        async def overlap():
            await asyncio.gather(*[repository.persist(channel) for _ in range(3)])

        asyncio.run(cancel_while_waiting())
        asyncio.run(overlap())

        self.assertEqual([False, True], [task.cancelled() for task in remembered])

    def test_memory_does_not_grow_with_finished_event_loops(self):
        repository = create_repository(UnevenStorage())
        channel = repository.create({})

        async def overlap():
            await asyncio.gather(*[repository.persist(channel) for _ in range(3)])

        def loops_after(runs: int) -> int:
            for _ in range(runs):
                asyncio.run(overlap())
            gc.collect()
            return sum(isinstance(item, asyncio.AbstractEventLoop) for item in gc.get_objects())

        self.assertEqual(loops_after(1), loops_after(5))

    def test_memory_does_not_grow_with_forgotten_channels(self):
        repository = create_repository(InMemoryStorage())

        async def use_and_forget(channels: int) -> int:
            for i in range(channels):
                channel = repository.create({})
                await asyncio.gather(repository.persist(channel), repository.delete(channel.id))
            gc.collect()
            return sum(isinstance(item, asyncio.Lock) for item in gc.get_objects())

        self.assertEqual(asyncio.run(use_and_forget(1)), asyncio.run(use_and_forget(50)))
