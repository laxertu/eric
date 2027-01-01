"""Work that must not stay half done when a task is cancelled, once or many times, or when the application shuts down."""
import asyncio
import time
from unittest import IsolatedAsyncioTestCase, TestCase

from eric_sse.cancellation import finish


class Backend:
    """Holds one message: taking it and giving it back need some time."""
    def __init__(self):
        self.messages = ['message']
        self.starts = 0

    async def take(self) -> str:
        self.starts += 1
        await asyncio.sleep(0.03)
        return self.messages.pop()

    async def give_back(self, message: str) -> None:
        self.starts += 1
        await asyncio.sleep(0.03)
        if message not in self.messages:  # Tolerates being repeated
            self.messages.append(message)

    async def fail(self) -> None:
        await asyncio.sleep(0.03)
        raise ConnectionError('backend down')


async def cancel_many_times(task: asyncio.Task) -> None:
    while not task.done():
        task.cancel()
        await asyncio.sleep(0.005)


class CancelledWork(IsolatedAsyncioTestCase):

    def setUp(self):
        self.backend = Backend()

    async def test_without_cancellations_the_result_is_returned_and_kept(self):
        self.assertEqual('message', await finish(self.backend.take, undo=self.backend.give_back))
        self.assertEqual([], self.backend.messages)

    async def test_any_number_of_cancellations_let_the_work_end_before_going_through(self):
        task = asyncio.create_task(finish(self.backend.take))
        await asyncio.sleep(0)

        await cancel_many_times(task)

        self.assertTrue(task.cancelled())
        self.assertEqual(([], 1), (self.backend.messages, self.backend.starts))

    async def test_what_was_taken_is_given_back_whatever_cancellations_arrive(self):
        task = asyncio.create_task(finish(self.backend.take, undo=self.backend.give_back))
        await asyncio.sleep(0)

        await cancel_many_times(task)

        self.assertTrue(task.cancelled())
        self.assertEqual((['message'], 2), (self.backend.messages, self.backend.starts))

    async def test_blocking_code_in_a_thread_ends_before_the_cancellation_goes_through(self):
        done = []

        def block():
            time.sleep(0.05)
            done.append('done')

        task = asyncio.create_task(finish(lambda: asyncio.get_running_loop().run_in_executor(None, block)))
        await asyncio.sleep(0)

        await cancel_many_times(task)

        self.assertEqual((True, ['done']), (task.cancelled(), done))

    async def test_errors_are_raised(self):
        with self.assertRaisesRegex(ConnectionError, 'backend down'):
            await finish(self.backend.fail)

    async def test_errors_after_a_cancellation_are_logged_and_the_cancellation_goes_through(self):
        async def fail_to_give_back(_):
            await self.backend.fail()

        for arguments in ((self.backend.fail,), (self.backend.take, fail_to_give_back)):
            task = asyncio.create_task(finish(*arguments))
            await asyncio.sleep(0)

            with self.assertLogs('eric_sse', level='ERROR') as logs:
                task.cancel()
                await asyncio.wait([task])

            self.assertTrue(task.cancelled())
            self.assertEqual(1, len(logs.output))
            self.assertIn('backend down', logs.output[0])

    async def test_callers_with_a_timeout_get_it(self):
        with self.assertRaises(asyncio.TimeoutError):
            await asyncio.wait_for(finish(self.backend.take, undo=self.backend.give_back), 0.01)

        self.assertEqual(['message'], self.backend.messages)

    if hasattr(asyncio, 'timeout'):  # Python 3.11
        async def test_callers_inside_a_timeout_block_get_it_and_can_go_on(self):
            with self.assertRaises(TimeoutError):
                async with asyncio.timeout(0.01):
                    await finish(self.backend.take, undo=self.backend.give_back)

            self.assertEqual(0, asyncio.current_task().cancelling())
            self.assertEqual('message', await finish(self.backend.take))

    async def test_work_can_have_its_own_timeout(self):
        async def give_up():
            await asyncio.wait_for(asyncio.sleep(10), 0.01)

        with self.assertRaises(asyncio.TimeoutError):
            await finish(give_up)

    async def test_work_that_cancels_itself_is_not_repeated(self):
        starts = []

        async def cancel_itself():
            starts.append(1)
            raise asyncio.CancelledError

        with self.assertRaises(asyncio.CancelledError):
            await finish(cancel_itself)

        self.assertEqual(1, len(starts))


class ShutDown(TestCase):
    """asyncio.run() cancels every task that is still running, also the one that does the work."""

    def shut_down_after(self, seconds: float, backend: Backend, already_cancelled: bool):
        async def main():
            task = asyncio.create_task(finish(backend.take, undo=backend.give_back))
            await asyncio.sleep(0.01)
            if already_cancelled:
                task.cancel()
            await asyncio.sleep(seconds - 0.01)

        asyncio.run(main())

    def test_work_ends_before_the_application_does(self):
        for moment, seconds, already_cancelled in (
            ('taking', 0.015, False),
            ('taking after a client left', 0.015, True),
            ('giving back after a client left', 0.045, True),
        ):
            with self.subTest(moment=moment):
                backend = Backend()

                self.shut_down_after(seconds, backend, already_cancelled)

                self.assertEqual(['message'], backend.messages)

    def test_blocking_code_in_a_thread_runs_only_once(self):
        runs = []

        def block():
            time.sleep(0.05)
            runs.append(1)

        async def main():
            asyncio.create_task(finish(lambda: asyncio.get_running_loop().run_in_executor(None, block)))
            await asyncio.sleep(0.01)

        asyncio.run(main())

        self.assertEqual([1], runs)
