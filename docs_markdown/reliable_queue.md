<a id="reliable-queue"></a>

# Reliable Queue

In the `eric_sse.queue_patterns` module.

With a plain queue, a message is gone once popped: if the consumer fails before handling it, e.g. the SSE client
disconnects, it’s lost. [`ReliableQueue`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue) keeps popped messages *in flight* until they
are acknowledged, so they can be delivered again. Delivery is *at least once*.

* [`pop()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.pop) returns a [`ReliableMessage`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableMessage) and keeps
  it in flight;
* [`ack()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.ack) removes it for good, once it’s been handled;
* [`nack()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.nack) puts it back in the queue at once;
* a message not acknowledged within `visibility_timeout` seconds expires, and `pop` puts it back in the queue. With
  `visibility_timeout=None` it stays in flight until `nack`.

Requeued messages go to the end of the queue.

**Usage**

```python
from eric_sse.message import Message
from eric_sse.queue_patterns import ReliableQueue

queue = ReliableQueue(visibility_timeout=30)

async def main():
    await queue.push(Message(msg_type='order', msg_payload={'id': 1}))

    msg = await queue.pop()
    try:
        await handle(msg.message)
        await queue.ack(msg.id)
    except Exception:
        await queue.nack(msg.id)
```

`ack` and `nack` return `False` if the message isn’t in flight: unknown id, already acknowledged, or already put
back in the queue because its visibility timeout expired. In the last case it will be delivered again.

If the wrapped queue fails while a message is being put back, `nack` raises its error and the message stays in flight,
so it can be put back later. A failure right after that can leave it both waiting and in flight, so it is delivered twice.

Calls to `ack`, `nack` and `pop` without a timeout can overlap on the same `ReliableQueue` instance, in the same
event loop. Whether several `pop` can wait at the same time depends on the wrapped queue. The default
[`InMemoryQueue`](reference/entities.md#eric_sse.queues.InMemoryQueue) supports only one: with two, one may get a message already queued only when its
timeout ends.

From other threads, use `asyncio.run_coroutine_threadsafe`. Instances sharing the same storage, e.g. in
different processes, are not coordinated.

**When expired messages come back**

Searching for them reads all the messages in flight, so `pop` doesn’t do it every time, but at most once per second, or
once per `visibility_timeout` if it’s shorter. An expired message may therefore come back up to a second late, plus the
time that a `pop` already waiting takes to end. The first `pop` of each queue object always searches, e.g. after a restart.

To put them back at once, call [`requeue_expired()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.requeue_expired): it always searches.

**Handling redeliveries**

As delivery is *at least once*, the same message can be handled twice, e.g. when a consumer handles it but fails before
acknowledging it. So handlers should be idempotent: handling a message again must have no further effect.

The library doesn’t discard duplicates, because only your application knows what makes two messages the same, and for
how long. Use a key of your domain, such as an order number, and let the storage that already keeps that data reject
repetitions, e.g. with a unique constraint:

```python
def handle(message):
    try:
        orders.insert(number=message.payload['order_number'])
    except DuplicateOrder:
        pass  # Already handled: nothing to do, and the message can be acknowledged
```

The message’s own id can be that key too, if the sender sets it and repeats it when sending the same message again. Read
it from `msg.message.id`: `msg.id` is the one to acknowledge with, and it’s different each time a message is pushed.

**What is returned**

A [`ReliableMessage`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableMessage) wraps the pushed message and adds:

* `id`: a new id to acknowledge it with, kept across redeliveries. It replaces the original message’s id;
* `deliveries`: how many times it has been popped. More than 1 means it is a redelivery;
* `message`: the original message.

It is a message itself, with the original `type` and `payload`.

**With channels**

A `ReliableQueue` is a [`Queue`](reference/entities.md#eric_sse.queues.Queue), so a channel can use it for its connections, e.g. through a
custom [`ConnectionsFactory`](reference/entities.md#eric_sse.connection.ConnectionsFactory) or [`queues()`](reference/persistence.md#eric_sse.builder.ChannelRepositoryBuilder.queues).
[`SSEChannel`](reference/prefabs.md#eric_sse.prefabs.SSEChannel) sends the message id as the SSE `id` field, so a client can acknowledge what it
received, e.g. calling an endpoint of your application that awaits `ack`.

If a client leaves while `on_message` is handling a message, the message stays in flight, and is delivered again after the
visibility timeout. With other queues it would be lost.

**Durability**

`ReliableQueue` wraps a queue for messages waiting to be popped, and a [`KvStorage`](reference/persistence.md#eric_sse.repository.KvStorage) for
in-flight ones. Both default to in-memory implementations. With durable ones, unacknowledged messages survive a restart:

```python
queue = ReliableQueue(queue=my_durable_queue, visibility_timeout=30, in_flight=my_durable_storage)
```

It can be pickled if both can, so it can be persisted by a queue repository.

**When a message can be lost**

`pop` takes a message from the queue, then stores it as in flight. If storing it fails, or `pop` is cancelled meanwhile,
the message goes back to the queue. If the queue refuses it, it’s kept in flight as already expired, and the next `pop`
delivers it. With `visibility_timeout=None` nothing expires: find it with
[`in_flight()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.in_flight) and call `nack`.

So a message is lost only if:

* both the queue and the storage refuse it. This is logged as an error;
* the process crashes between the two steps. The queue and the storage are independent, so both can’t change in a single one.

If your application can’t accept it, write a [`Queue`](reference/entities.md#eric_sse.queues.Queue) that moves messages atomically in one backend,
e.g. in a database transaction or with the Redis `LMOVE` command.

See [Queue patterns](reference/queue_patterns.md) for the classes.
