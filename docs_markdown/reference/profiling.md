<a id="module-eric_sse.profiling"></a>

<a id="profiling"></a>

# Profiling

Profiling decorators for queues and listeners.

They wrap an existing queue or listener, delegate every call to it, and measure how many times its main methods
are called and how long they take:

```default
queue = ProfiledQueue(InMemoryQueue())
listener = ProfiledListener(MyListener())
channel.register_connection(Connection(listener=listener, queue=queue))
...
print(queue.push_stats.calls, queue.push_stats.total_time, listener.on_message_stats.mean_time)
```

<a id="eric_sse.profiling.CallStats"></a>

### *class* CallStats

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Number of calls of a method and the total time they took, in seconds. Calls that raise are counted too.

<a id="eric_sse.profiling.CallStats.__init__"></a>

#### \_\_init_\_()

* **Return type:**
  None

<a id="eric_sse.profiling.CallStats.record"></a>

#### record(elapsed)

Adds a call that took **elapsed** seconds.

* **Parameters:**
  **elapsed** ([*float*](https://docs.python.org/3/builtins/functions.html#float))
* **Return type:**
  None

<a id="eric_sse.profiling.CallStats.total_time"></a>

#### *property* total_time *: [float](https://docs.python.org/3/builtins/functions.html#float)*

Total time of all calls, in seconds.

<a id="eric_sse.profiling.CallStats.mean_time"></a>

#### *property* mean_time *: [float](https://docs.python.org/3/builtins/functions.html#float)*

Mean time per call, in seconds. 0 if there were no calls.

<a id="eric_sse.profiling.ProfiledQueue"></a>

### *class* ProfiledQueue

Bases: [`Queue`](entities.md#eric_sse.queues.Queue)[[`MIn`](entities.md#eric_sse.message.MIn), [`MOut`](entities.md#eric_sse.message.MOut)]

Wraps a queue and profiles its [`push()`](#eric_sse.profiling.ProfiledQueue.push) and [`pop()`](#eric_sse.profiling.ProfiledQueue.pop).

Each message of a [`push_to_many()`](#eric_sse.profiling.ProfiledQueue.push_to_many), e.g. in a broadcast, counts as a push. Queues are pushed together, so the time
of the call is divided equally among its messages.

Times include waiting: a [`pop()`](#eric_sse.profiling.ProfiledQueue.pop) with a timeout lasts until a message arrives,
or the timeout expires. Empty pops raising a [`NoMessagesException`](exceptions.md#eric_sse.exception.NoMessagesException) are counted too.

* **Parameters:**
  **queue** ([*Queue*](entities.md#eric_sse.queues.Queue)) – The profiled queue.

<a id="eric_sse.profiling.ProfiledQueue.__init__"></a>

#### \_\_init_\_(queue)

* **Parameters:**
  **queue** ([*Queue*](entities.md#eric_sse.queues.Queue) *[*[*MIn*](entities.md#eric_sse.message.MIn) *,* [*MOut*](entities.md#eric_sse.message.MOut) *]*)
* **Return type:**
  None

<a id="eric_sse.profiling.ProfiledQueue.queue"></a>

#### *property* queue *: [Queue](entities.md#eric_sse.queues.Queue)[[MIn](entities.md#eric_sse.message.MIn), [MOut](entities.md#eric_sse.message.MOut)]*

The profiled queue.

<a id="eric_sse.profiling.ProfiledQueue.push"></a>

#### *async* push(message)

Adds a message. If it is cancelled, the message may have been pushed or not.

* **Parameters:**
  **message** ([*MIn*](entities.md#eric_sse.message.MIn))
* **Return type:**
  None

<a id="eric_sse.profiling.ProfiledQueue.push_to_many"></a>

#### *async classmethod* push_to_many(pushes)

Pushes each message to its queue, for backends that can do it in fewer calls, e.g. in a single round trip.

Queues that don’t override it are pushed one by one, with [`push()`](#eric_sse.profiling.ProfiledQueue.push). Broadcasts call it once per class,
with all the queues of that class. Subclasses inherit the override: if one of them redefines [`push()`](#eric_sse.profiling.ProfiledQueue.push), it
must redefine this method too.

If it is cancelled, each message may have been pushed or not.

* **Parameters:**
  **pushes** ([*Sequence*](https://docs.python.org/3/library/typing.html#typing.Sequence) *[*[*tuple*](https://docs.python.org/3/builtins/stdtypes.html#tuple) *[*[*ProfiledQueue*](#eric_sse.profiling.ProfiledQueue) *[*[*MIn*](entities.md#eric_sse.message.MIn) *,* [*MOut*](entities.md#eric_sse.message.MOut) *]* *,* [*MIn*](entities.md#eric_sse.message.MIn) *]* *]*) – Pairs of queue and message. Queues are instances of this very class.
* **Returns:**
  The error of each push, in the same order, or None if it succeeded. An error must not stop the others.
* **Return type:**
  [list](https://docs.python.org/3/builtins/stdtypes.html#list)[[Exception](https://docs.python.org/3/builtins/exceptions.html#Exception) | None]

<a id="eric_sse.profiling.ProfiledQueue.pop"></a>

#### *async* pop(timeout=0)

Next message from the queue.

If it is cancelled, e.g. because the client of a stream left, no message must be lost: either it stays in the
queue, or it is put back. This matters when the backend goes on after the cancellation, as threads do, and servers
that have already got the request: they may still take a message. [`finish()`](cancellation.md#eric_sse.cancellation.finish)
helps with it, see `SqliteQueue` in `examples/tutorial_kv_storage.py`.

* **Parameters:**
  **timeout** ([*float*](https://docs.python.org/3/builtins/functions.html#float)) – Seconds to wait for a message. With 0 it returns a message already queued, or raises at once.
* **Return type:**
  [*MOut*](entities.md#eric_sse.message.MOut)

Raises a [`NoMessagesException`](exceptions.md#eric_sse.exception.NoMessagesException) if no message is available, after waiting
**timeout** seconds.

<a id="eric_sse.profiling.ProfiledListener"></a>

### *class* ProfiledListener

Bases: [`MessageQueueListener`](entities.md#eric_sse.listener.MessageQueueListener)[[`M`](entities.md#eric_sse.message.M)]

Wraps a listener and profiles its [`on_message()`](#eric_sse.profiling.ProfiledListener.on_message), and its processing of messages if it is a
[`DataProcessingListener`](prefabs.md#eric_sse.prefabs.DataProcessingListener).

It delegates every other call to it.

Processing is recorded where it runs: with a `ProcessPoolExecutor` that’s another process, so
[`process_stats`](#eric_sse.profiling.ProfiledListener.process_stats) stays empty in this one.

* **Parameters:**
  **listener** ([*MessageQueueListener*](entities.md#eric_sse.listener.MessageQueueListener)) – The profiled listener.

<a id="eric_sse.profiling.ProfiledListener.__init__"></a>

#### \_\_init_\_(listener)

* **Parameters:**
  **listener** ([*MessageQueueListener*](entities.md#eric_sse.listener.MessageQueueListener) *[*[*M*](entities.md#eric_sse.message.M) *]*)
* **Return type:**
  None

<a id="eric_sse.profiling.ProfiledListener.listener"></a>

#### *property* listener *: [MessageQueueListener](entities.md#eric_sse.listener.MessageQueueListener)[[M](entities.md#eric_sse.message.M)]*

The profiled listener.

<a id="eric_sse.profiling.ProfiledListener.on_message_stats"></a>

#### *property* on_message_stats *: [CallStats](#eric_sse.profiling.CallStats)*

Times include what [`on_message()`](#eric_sse.profiling.ProfiledListener.on_message) awaits.

<a id="eric_sse.profiling.ProfiledListener.process_stats"></a>

#### *property* process_stats *: [CallStats](#eric_sse.profiling.CallStats)*

Messages processed by [`process_queue()`](prefabs.md#eric_sse.prefabs.DataProcessingChannel.process_queue).

<a id="eric_sse.profiling.ProfiledListener.on_message"></a>

#### *async* on_message(msg)

Event handler. The channel awaits it when a message is delivered, before returning the message to the client.

It runs on the event loop: await what takes time, and run blocking code in a thread, e.g. with
`asyncio.to_thread`. Meanwhile other connections go on, while the next messages of this one wait.

* **Parameters:**
  **msg** ([*M*](entities.md#eric_sse.message.M))
* **Return type:**
  None

<a id="eric_sse.profiling.ProfiledListener.processor"></a>

#### processor()

Function [`process_queue()`](prefabs.md#eric_sse.prefabs.DataProcessingChannel.process_queue) runs in its executor for every message.

Raises a TypeError by default, as only a [`DataProcessingListener`](prefabs.md#eric_sse.prefabs.DataProcessingListener) can process messages.
A listener that wraps another one should delegate it, as [`ProfiledListener`](#eric_sse.profiling.ProfiledListener) does.

* **Return type:**
  [*Callable*](https://docs.python.org/3/library/typing.html#typing.Callable)[[[*M*](entities.md#eric_sse.message.M)], None]

<a id="eric_sse.profiling.ProfiledListener.process"></a>

#### process(msg)

Processes a message with the wrapped listener. Public, as executors using processes look it up by name.

* **Parameters:**
  **msg** ([*M*](entities.md#eric_sse.message.M))
* **Return type:**
  None

<a id="eric_sse.profiling.ProfiledListener.on_registered"></a>

#### on_registered(channel, connection_id)

Hook called when the listener is registered to **channel**, through connection **connection_id**, see
[`register_connection()`](entities.md#eric_sse.entities.AbstractChannel.register_connection). Also called when a channel is loaded from
persistence. Does nothing by default: override it if the listener needs its channel or its address, e.g. to
dispatch messages.

* **Parameters:**
  * **channel** ([*AbstractChannel*](entities.md#eric_sse.entities.AbstractChannel) *[**Any* *,* [*M*](entities.md#eric_sse.message.M) *]*)
  * **connection_id** ([*str*](https://docs.python.org/3/builtins/stdtypes.html#str))
* **Return type:**
  None
