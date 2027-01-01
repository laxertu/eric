<a id="cancellation"></a>

# Cancellation

For authors of queues and storages, see [Writing a queue or a storage](../docs.md#writing-a-backend).

<a id="module-eric_sse.cancellation"></a>

Finishing work that must not stay half done when a task is cancelled, e.g. because a client left or the application is
shutting down.

<a id="eric_sse.cancellation.finish"></a>

### *async* finish(work, undo=None)

Runs **work** to its end, whatever cancellations arrive meanwhile. If there were any, then it raises the
`CancelledError`, otherwise it returns the result.

Authors of queues and storages need it where a cancellation would lose something: to clean up after one, as another
one can interrupt the clean-up, and to run blocking code in threads, that a cancellation doesn’t stop. If **work**
takes something from the backend, **undo** gives it back, as nobody will receive it:

```default
def take():
    return asyncio.get_running_loop().run_in_executor(None, self.client.take)

return await finish(take, undo=self.give_back)
```

**work and undo may run twice**, and must tolerate it. When `asyncio.run` shuts down it cancels every task, also the
one that runs them: then they start again. This doesn’t happen if they return a future of `run_in_executor`, as
above, because it isn’t a task. `asyncio.to_thread` does create one here.

It has a cost: a cancelled task takes longer to end, and never does if **work** doesn’t. So don’t use it to wait for
messages, and give timeouts to calls to remote backends.

* **Parameters:**
  * **work** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[* *]* *,* [*Awaitable*](https://docs.python.org/3/library/typing.html#typing.Awaitable) *[**T* *]* *]*) – Function that starts the work, e.g. a coroutine function without parameters.
  * **undo** ([*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable) *[* *[**T* *]* *,* [*Awaitable*](https://docs.python.org/3/library/typing.html#typing.Awaitable) *[*[*Any*](https://docs.python.org/3/library/typing.html#typing.Any) *]* *]*  *|* *None*) – Called with the result of **work**, only after a cancellation. It can’t be interrupted either.
* **Return type:**
  *T*

Errors are raised. After a cancellation they are logged instead, and the `CancelledError` is raised from them, so that
timeouts and task groups work as usual.
