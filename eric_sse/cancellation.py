"""
Finishing work that must not stay half done when a task is cancelled, e.g. because a client left or the application is
shutting down.
"""
import asyncio
from typing import Any, Awaitable, Callable, TypeVar

from eric_sse import get_logger

logger = get_logger()

T = TypeVar('T')


async def finish(work: Callable[[], Awaitable[T]], undo: Callable[[T], Awaitable[Any]] | None = None) -> T:
    """
    Runs **work** to its end, whatever cancellations arrive meanwhile. If there were any, then it raises the
    ``CancelledError``, otherwise it returns the result.

    Authors of queues and storages need it where a cancellation would lose something: to clean up after one, as another
    one can interrupt the clean-up, and to run blocking code in threads, that a cancellation doesn't stop. If **work**
    takes something from the backend, **undo** gives it back, as nobody will receive it::

        def take():
            return asyncio.get_running_loop().run_in_executor(None, self.client.take)

        return await finish(take, undo=self.give_back)

    **work and undo may run twice**, and must tolerate it. When ``asyncio.run`` shuts down it cancels every task, also the
    one that runs them: then they start again. This doesn't happen if they return a future of ``run_in_executor``, as
    above, because it isn't a task. ``asyncio.to_thread`` does create one here.

    It has a cost: a cancelled task takes longer to end, and never does if **work** doesn't. So don't use it to wait for
    messages, and give timeouts to calls to remote backends.

    :param work: Function that starts the work, e.g. a coroutine function without parameters.
    :param undo: Called with the result of **work**, only after a cancellation. It can't be interrupted either.

    Errors are raised. After a cancellation they are logged instead, and the ``CancelledError`` is raised from them, so that
    timeouts and task groups work as usual.
    """
    cancelled = False
    try:
        while True:
            running = asyncio.ensure_future(work())
            interrupted = False
            while not running.done():
                try:
                    await asyncio.wait([running])
                except asyncio.CancelledError:
                    interrupted = True
            cancelled = cancelled or interrupted
            if not (interrupted and running.cancelled()):
                break
            # Both have been cancelled: the event loop is shutting down. Every new start needs another cancellation
        result = running.result()
        if cancelled and undo is not None:
            await finish(lambda: undo(result))
    except Exception as e:
        if not cancelled:
            raise
        logger.error(f'Error in work that went on after a cancellation: {e!r}')
        raise asyncio.CancelledError() from e
    if cancelled:
        raise asyncio.CancelledError()
    return result
