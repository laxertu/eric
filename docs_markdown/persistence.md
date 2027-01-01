<a id="persistence"></a>

# Persistence

![image](_static/persistence_layer_class_diagram.png)

Base classes for channels and connections repositories.
The main idea is that a repository relies on some KV storage engine abstraction, and uses it for storing its own configuration, and its correspondant composites repositories to build final objects to return.

<a id="builder"></a>

# Builder

[`ChannelRepositoryBuilder`](reference/persistence.md#eric_sse.builder.ChannelRepositoryBuilder) is the easiest way to get a working persistence layer. By default it
stores everything in one storage instance, each kind of object under its own namespace:

```default
from eric_sse.builder import ChannelRepositoryBuilder
from eric_sse.prefabs import SSEChannel

repository = ChannelRepositoryBuilder(SSEChannel, my_storage).listeners(MyListener).build()

async def create_channel():
    channel = repository.create({'retry_timeout_milliseconds': 100})
    connection = channel.add_connection()
    await repository.persist(channel)
```

Persistence is always explicit: channels and their connections are stored when you call `persist`. Messages are
persisted by queues themselves, so `dispatch` and `broadcast` do not need a `persist`.

<a id="interrupted-and-simultaneous-operations"></a>

## Interrupted and simultaneous operations

If `persist` or `delete` fails or is cancelled, part of it may have been done. Repeat it, or delete the channel.
Meanwhile the channel loads without the connections that are not completely stored.

There is one exception: if a connection was replaced by another one with the same id, and persisting it is interrupted, it
may load with the new listener and the old queue, with its messages. Repeat `persist` with the channel you have in
memory before loading it.

Operations on the same channel run one at a time, in the order you call them, and those on different channels don’t wait
for each other. This works inside one repository object: create one and share it. It doesn’t cover other processes, other
repository objects on the same storage, or a sequence of yours such as “load, change, persist”.

To write your own storage, see [Writing a queue or a storage](docs.md#writing-a-backend), and [How to test a custom channel repository](howto_repository.md) to test it.

See [Persistence](reference/persistence.md) for the classes.
