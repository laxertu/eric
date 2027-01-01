<a id="reliable-queue"></a>

# Reliable Queue

In the `eric_sse.queue_patterns` module.

With a plain queue, a message is gone once popped: if the consumer fails before handling it, e.g. the SSE client
disconnects, it’s lost. [`ReliableQueue`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue) keeps popped messages *in flight* until they
are acknowledged, so they can be delivered again. Delivery is *at least once*.

* [`pop()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.pop) and [`wait_pop()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.wait_pop)
  return a [`ReliableMessage`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableMessage) and keep it in flight;
* [`ack()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.ack) removes it for good, once it’s been handled;
* [`nack()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.nack) puts it back in the queue at once;
* a message not acknowledged within `visibility_timeout` seconds is put back in the queue by
  [`requeue_expired()`](reference/queue_patterns.md#eric_sse.queue_patterns.ReliableQueue.requeue_expired), that `pop` and `wait_pop` call before popping.
  With `visibility_timeout=None` it stays in flight until `nack`.

Requeued messages go to the end of the queue.

**Usage**

```python
from eric_sse.queue_patterns import ReliableQueue

queue = ReliableQueue(visibility_timeout=30)
queue.push(Message(msg_type='order', msg_payload={'id': 1}))

msg = queue.pop()
try:
    handle(msg.message)
    queue.ack(msg.id)
except Exception:
    queue.nack(msg.id)
```

`ack` and `nack` return `False` if the message isn’t in flight: unknown id, already acknowledged, or already put
back in the queue because its visibility timeout expired. In the last case it will be delivered again.

If the wrapped queue fails while a message is being put back, `nack` raises its error and the message stays in flight,
so it can be put back later. A failure right after that can leave it both waiting and in flight, so it is delivered twice.

`ack`, `nack` and `pop` calls on the same `ReliableQueue` instance can come from several threads, if the
wrapped queue and the storage allow it. Instances sharing the same storage, e.g. in different processes, are not
coordinated.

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
received, e.g. calling an endpoint of your application that calls `ack`.

**Durability**

`ReliableQueue` wraps a queue for messages waiting to be popped, and a [`KvStorage`](reference/persistence.md#eric_sse.repository.KvStorage) for
in-flight ones. Both default to in-memory implementations. With durable ones, unacknowledged messages survive a restart:

```python
queue = ReliableQueue(queue=my_durable_queue, visibility_timeout=30, in_flight=my_durable_storage)
```

It can be pickled if both can, so it can be persisted by a queue repository.

There is one moment when a message can still be lost: if the process crashes after taking it from the queue and before
storing it as in flight. The queue and the storage are independent, so both can’t change in a single step. If your
application can’t accept it, write a [`Queue`](reference/entities.md#eric_sse.queues.Queue) that moves messages atomically in one backend, e.g.
in a database transaction or with the Redis `LMOVE` command.

See [Queue patterns](reference/queue_patterns.md) for the classes.
