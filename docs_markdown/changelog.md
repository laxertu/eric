<a id="changelog"></a>

# Changelog

4.0.0

Everything that may wait for a backend is async only: if you await it, it may wait, if it is a plain method, it never does. See [Upgrading to 4.0](upgrading_4.md). eric-redis-queues and eric-api don’t support this version yet: stay on eric-sse<4 with them

* BREAKING: AbstractChannel.dispatch() and broadcast() are async. Removed dispatch_async(): dispatch() replaces it
* BREAKING: removed AbstractChannel.deliver_next(): use “await channel.wait_next(connection_id, 0)”
* BREAKING: MessageQueueListener.on_message() is async and runs on the event loop, so listeners can dispatch messages or wait for something slow. A client that leaves cancels it: its message is lost, unless the queue is a ReliableQueue
* BREAKING: DataProcessingChannel.process_queue() runs the new DataProcessingListener.process(), a plain method, instead of on_message(). It raises a TypeError for other listeners, before taking any message
* BREAKING: SimpleDistributedApplicationListener.dispatch_to() is async. Actions are still plain functions
* BREAKING: methods of QueuingErrorHandler and ListenerErrorHandler, and DeadLetterHandler._dead_letter(), are async
* BREAKING: Queue has only push(), pop(timeout) and push_to_many(), all async. Removed push_async() and wait_pop(). The library no longer runs queues in threads: those with a blocking client have to do it
* BREAKING: InMemoryQueue is not thread-safe: from other threads, use asyncio.run_coroutine_threadsafe()
* BREAKING: ack(), nack(), requeue_expired() and in_flight() of ReliableQueue are async
* BREAKING: methods of KvStorage and of all repositories are async, except create(). load_all(), load_ids() and fetch_by_prefix() return lists
* BREAKING: a stream belongs to the connection it started with. If register_connection() replaces it with another one with the same id, the stream ends with an InvalidConnectionException, and so does process_queue(). Before, it went on with the messages of the new one
* BREAKING: ReliableQueue.pop() looks for expired messages at most once per second, or per visibility_timeout if it is shorter, as it reads all those in flight. The first pop() of each object always does it. Call requeue_expired() to do it at once
* BREAKING: ProfiledQueue counts all pops in pop_stats: removed wait_pop_stats. ProfiledListener counts processed messages in process_stats
* BREAKING: contracts must be mixed with IsolatedAsyncioTestCase. A plain TestCase raises a TypeError, as it would pass without running them
* BREAKING: AbstractChannel._pop_next() and \_on_listener_error(), for subclasses, are async. \_pop_next() accepts a timeout. Added \_check_registered(), to notice that a connection has been replaced
* Added cancellation module: finish() runs some work to its end when a task is cancelled, e.g. because a client left. Authors of queues and storages need it to run blocking clients in threads, and with async clients that leave a request running when they are cancelled
* process_queue() takes at most max_workers messages at a time: it yields results while messages go on arriving, and if the caller stops early the others stay in the queue
* ChannelRepository runs the operations on the same channel one at a time: a channel deleted while it is being persisted leaves nothing in the storage
* Connections are written and deleted in batches: storages can override the new KvStorage.upsert_many() and delete_many(), e.g. to use a single round trip. Repositories have persist_many() and delete_many(). The defaults call the single methods
* ReliableQueue and ProfiledQueue push broadcasts together, if the queues they wrap can
* A broadcast calls before_dispatch() for all the connections before the first push, whatever their queues. In 3.2.0 only queues with push_to_many() did. Queues are pushed class by class, in the order in which each class first appears, and push error handlers are called after all the pushes
* FIX: a channel whose persist() was interrupted could leave listeners and queues that delete() didn’t find. The id of a connection is now written first
* FIX: ReliableQueue no longer loses a message if storing it in flight fails: it is put back. If the queue refuses it, it is kept in flight as expired, and the next pop() delivers it. With visibility_timeout=None nothing expires: find it with in_flight() and call nack()
* FIX: ReliableQueue.requeue_expired() could put back a message that had just been delivered again
* FIX: all the responses of an action of SimpleDistributedApplicationListener go to the same connection. If the sender is replaced meanwhile, the rest are not sent, and listener error handlers get an InvalidConnectionException
* ChannelContract, QueueContract and ChannelRepositoryContract check replaced connections, messages pushed together, channels deleted while they are persisted, and channels with incomplete connections
* Docs: added Upgrading to 4.0 page, and how to write a queue or a storage, cancellation included. The documentation of previous versions is kept in the docs_archive directory of the repository

3.2.0

* Added AbstractChannel.dispatch_async() and Queue.push_async(), that don’t block the event loop while a message is pushed. Queues that only implement push() run it in a thread. InMemoryQueue needs no thread
* Queues can push to many of them at once, e.g. in a single round trip: override Queue.push_to_many(), and broadcasts use it. For these queues, before_dispatch() is called for all the connections before the first push. Nothing changes for the others
* Storages can read many keys at once: override KvStorage.fetch_many(), and loading a channel uses it. Listener and queue repositories have load_many()
* Added load_ids() to channel repositories: ids of all channels, without loading their connections
* Connections whose listener or queue is not stored, e.g. because another process is deleting them, are skipped with a warning when a channel is loaded. They made it fail before. ChannelRepositoryContract checks it
* AbstractChannel.get_connections() returns a copy, so connections can be added and removed while looping over it
* QueueContract, ChannelErrorHandlingContract and ChannelRepositoryContract check the new methods. Custom queues, storages, listeners and queues repositories pass with the defaults. A custom connections repository may fail the check about missing listeners and queues
* Docs: which methods block, and how to use them from async code

3.1.1

* FIX: SimpleDistributedApplicationListener no longer hides a KeyError raised by an action as “Unknown action”: it is logged as an error and passed to listener error handlers, like any other exception. Applications may see errors that were silent before
* FIX: ReliableQueue no longer loses a message when the wrapped queue fails while putting it back, on nack() or after its visibility timeout: it stays in flight
* FIX: the default Queue.wait_pop() no longer loses a message when it is cancelled, e.g. because a client disconnects: it is put back, at the end of the queue. It affected custom queues that don’t override it, also wrapped in a ReliableQueue
* QueueContract checks that a cancelled wait loses no message: custom queues overriding wait_pop() may fail it
* FIX: SocketServer no longer empties the queue of a client that left: the stream ends at the next message, the only one lost, and connections of ‘w’ streams are removed. A client that leaves is logged at INFO
* FIX: SocketServer streams go at the pace of the client: messages wait in their queue instead of being buffered in memory without limit
* FIX: SocketServer shutdown no longer hangs on Python 3.12+ when a client doesn’t read its stream
* FIX: an error handler that raises no longer stops a broadcast, skips the other handlers, hides the original error or loses the popped message: its error is logged. Handlers can’t interrupt a dispatch by raising anymore. ChannelErrorHandlingContract checks it
* FIX: SimpleDistributedApplicationListener can be persisted by storages that serialise values, e.g. with pickle: it no longer includes its channel, with all its connections. Its actions must be serialisable too
* Docs: warning about the security of pickle in storages, how to persist listeners that keep live objects, and when a ReliableQueue can still lose a message

3.1.0

* FIX: SimpleDistributedApplicationListener.dispatch_to() keeps the message id, that was dropped when signing the message
* SocketServer accepts an optional message id, key “i”, on dispatch and broadcast. Added message_id parameter to SocketClient.dispatch() and broadcast_message()
* Docs: Reliable Queue page explains why handlers should be idempotent, and how

3.0.1

* FIX: ChannelErrorHandlingContract passes outside eric’s own test suite (#53): its traceback test captures the eric_sse logger at DEBUG level, and BrokenQueue extends Queue instead of InMemoryQueue, so serialising storages can persist it
* Docs: fixed semantic versioning link in the index page. Method names in the overview and in the KvStorage tutorial link to the reference

3.0.0

* Python 3.12, 3.13 and 3.14 support, tested in CI
* FIX: SocketServer shutdown no longer hangs on Python 3.12+ (SIGTERM was ignored): it closes every client connection when its command is done, and ends open streams (‘l’, ‘w’) on shutdown. SocketClient.stream closes its connection when the stream ends
* SocketServer.shutdown() returns when the shutdown is complete, and main() returns after it instead of raising CancelledError. Signal handlers are removed on shutdown
* BREAKING: SocketServer.cc is an instance attribute, so servers no longer share channels. Pass a ChannelContainer as channels to the constructor to give a server existing channels. connect_callback and handle_command are instance methods
* SocketServer accepts a channel_factory, used by the ‘c’ verb, e.g. lambda: repository.create({}). Creates plain SSEChannel by default
* Contracts ship with the library, in eric_sse.contracts: ChannelRepositoryContract, ChannelContract, ChannelErrorHandlingContract, QueueContract and ReliableQueueContract moved there from test/, with the test doubles they use (eric_sse.contracts.doubles). Docs: added Verifying custom implementations page
* Docs: added Tutorials, with a complete in-memory example and a persistence one with a custom KvStorage (SQLite). Both are in examples/ and run by the test suite
* Added KvListenerRepository and KvQueueRepository to repository module
* FIX: SimpleDistributedApplicationListener.set_action now rejects reserved action names ‘start’ and ‘stop’
* FIX: AbstractChannelRepository.delete no longer fails with InMemoryStorage when channel has connections
* KvStorage.fetch_by_prefix implementations must now tolerate deletions while results are iterated
* Added PrefixedStorage, a namespaced view of a KvStorage
* Listener and queue repositories now create the instances they persist: added create() to ListenerRepositoryInterface and QueueRepositoryInterface. KvListenerRepository accepts a listener_class, KvQueueRepository a queue_factory
* ConnectionRepositoryInterface is now a ConnectionsFactory: ConnectionRepository.create() delegates to listeners and queues repositories. create() methods never persist
* Channel repositories inject their connections repository as connections_factory into the channels they build. Removed connections_factory from AbstractChannelRepository constructor and ChannelRepositoryInterface
* Channels describe their own persisted state: added AbstractChannel.to_dict() and from_dict(). SSEChannel and DataProcessingChannel extend to_dict()
* AbstractChannelRepository and SSEChannelRepository replaced by a concrete ChannelRepository(storage, connections_repository, channel_class), covering every channel type. persist() raises a TypeError on channels of other classes
* DataProcessingChannel accepts channel_id and connections_factory
* Added ChannelRepositoryBuilder (builder module): wires channel, connections, listeners and queues repositories over one storage, with per-part overrides
* Connection, ConnectionsFactory, KvListenerRepository and KvQueueRepository are now generic on listener and queue types
* FIX: ConnectionRepository.load_all no longer returns connections of channels whose id starts with the given channel id
* Removed facade module
* KvQueueRepository and InMemoryQueue docs: a queue class decides what of its state is serialised; InMemoryQueue is in-process only
* Removed unused attribute from InMemoryQueue
* BREAKING: Queue.pop() accepts a timeout (seconds, default 0: return immediately). Queue implementations must accept it
* Added Queue.wait_pop(timeout), an async wait for the next message. The default runs pop() in a worker thread; InMemoryQueue waits natively, without threads or polling, and its push() wakes the waiting consumer from any thread. InMemoryQueue has a single consumer: concurrent wait_pop() calls on the same queue are not supported
* Added AbstractChannel.wait_next(listener_id, timeout), async counterpart of deliver_next()
* Added channel hooks, overridable methods that do nothing by default: on_listener_added, on_listener_removed, on_stream_start, on_stream_end, before_dispatch (transform or drop messages, broadcast included) and on_error (return False to end the stream)
* After an unexpected error, message_stream() waits wait_timeout_seconds before trying again, so a failing backend no longer makes it spin
* message_stream() starts the listener itself: no more listener.start() before streaming. Stopping the listener still ends the stream
* BREAKING: watch() is an async generator: use “async for m in channel.watch()”. Its listener is removed when the stream ends
* Error messages yield by message_stream() have a serialisable payload, {‘error’: exception class name, ‘message’: str(exception)}, instead of the exception. The stream ends after an invalid listener or channel error, instead of repeating it forever
* add_listener() and register_listener() go through register_connection(), so subclasses can set up every new connection in one place
* FIX: SimpleDistributedApplicationChannel sets itself on listeners created by add_listener() or loaded from persistence, not only on register_listener(). dispatch_to() on a listener without channel raises an InvalidChannelException
* Added ConnectionRepositoryInterface.load_ids(channel_id): connection ids without loading listeners and queues. ChannelRepository.persist() and delete() use it, so they no longer load every listener and queue of the channel
* ChannelRepository.delete() is idempotent and no longer loads the channel
* message_stream waits for messages instead of polling, so idle streams no longer consume CPU. It checks whether its listener is still running every AbstractChannel.wait_timeout_seconds (default 1). stream_delay_seconds is now only an optional pause after each delivered message
* Added error handlers (handlers module): QueuingErrorHandler (push and pop errors) and ListenerErrorHandler (on_message errors), registered with AbstractChannel.add_queuing_error_handler() and add_listener_error_handler(), or on every channel of a repository with ChannelRepositoryBuilder.queuing_error_handler() and listener_error_handler(). Handler methods receive the listener id. Errors are re-raised after handlers, or logged where the channel swallows them. Handlers are not persisted
* Added queue_patterns module with the Dead Letter pattern: DeadLetterHandler pushes messages whose push or on_message fails to a dead letter queue, wrapped in a DeadLetter carrying the original message, the listener id it was meant for and the error
* Docs: added Error handling page
* BREAKING: removed UniqueMessage. MessageContract has an optional id property (None by default): Message and SignedMessage accept msg_id
* SSEChannel.adapt() adds the SSE “id” field to messages with an id
* Queue is generic on the type of messages pushed and popped, Queue[MIn, MOut], e.g. Queue[SignedMessage, SignedMessage]. They differ when a queue transforms messages: ReliableQueue is a Queue[MessageContract, ReliableMessage]. InMemoryQueue[M] is a Queue[M, M]. Plain Queue holds any message
* Added the Reliable Queue pattern to queue_patterns: ReliableQueue keeps popped messages in flight, wrapped in a ReliableMessage with an id, until ack(). nack() and a visibility timeout put them back in the queue. In-flight messages are kept in a KvStorage
* DeadLetter exposes the original message id
* Docs: added Dead Letter and Reliable Queue pages
* MessageQueueListener is generic on the type of messages it handles, e.g. MessageQueueListener[SignedMessage]. SimpleDistributedApplicationListener is a MessageQueueListener[SignedMessage]
* AbstractChannel is generic on the type of messages it dispatches and delivers, AbstractChannel[MIn, MOut], as its queues are Queue[MIn, MOut] and its listeners MessageQueueListener[MOut]: dispatch, broadcast and before_dispatch use MIn, deliver_next, wait_next and adapt use MOut. SSEChannel and DataProcessingChannel are generic too, SimpleDistributedApplicationChannel is an SSEChannel[SignedMessage, SignedMessage]. Plain channels, listeners and queues handle any message
* BREAKING: stream errors are no longer adapted as ‘error’ messages: message_stream() yields them through the new abstract AbstractChannel.adapt_error(exception). Channels extending AbstractChannel directly must implement it; SSEChannel and DataProcessingChannel return {‘event’: ‘error’, ‘data’: {‘error’: exception class name, ‘message’: str(exception)}}, plus ‘retry’ for SSEChannel
* Added InternalStreamError to exceptions module: message_stream() yields it instead of unexpected errors, hiding their details from clients. Before, their payload was None
* Docs: added Stream errors section to Error handling page
* Added MessageQueueListener.on_registered(channel) hook, called by AbstractChannel.register_connection() for every listener, including listeners created or loaded from persistence. Does nothing by default
* BREAKING: SimpleDistributedApplicationListener.set_channel() removed: the listener keeps its channel in on_registered(), so it works on any channel, not only on SimpleDistributedApplicationChannel
* FIX: InMemoryQueue.wait_pop() raised a NoMessagesException on timeout even if a message had just arrived, with its wake-up still pending. It now checks the queue after waiting
* BREAKING: added StoppedListenerException to exceptions module. AbstractChannel.deliver_next() and wait_next() raise it when the listener is not running, also if its queue is empty: before, they raised a NoMessagesException. NoMessagesException now only means an empty queue
* message_stream() yields a StoppedListenerException through adapt_error() and ends, as for invalid listener or channel errors
* Added AbstractChannel.on_wait_timeout(listener) hook, called by message_stream() each time it waits wait_timeout_seconds with no message. Not an error: nothing is yielded. Does nothing by default
* Added profiling module: ProfiledQueue and ProfiledListener wrap a queue or a listener and record number of calls and total time of push, pop, wait_pop and on_message, in CallStats objects
* BREAKING: removed KvStorage.fetch_all. fetch_by_prefix(‘’) returns all items: storages wrapped in a PrefixedStorage, as ChannelRepositoryBuilder does, never had their fetch_all called
* Tests: added ChannelRepositoryContract (test/repository_contract.py), use case tests built from a ChannelRepositoryBuilder that every storage or custom repository has to pass
* BREAKING: KvListenerRepository and ChannelRepositoryBuilder.listeners() take a listener_factory instead of a listener_class: any callable returning a listener, as queues already do, so listeners needing arguments, e.g. ProfiledListener, can be created through the Builder. Passing a class still works; only the listener_class keyword is gone
* FIX: DataProcessingChannel.process_queue() bypassed error handlers and processed queues of stopped listeners. It now handles errors as deliver_next() does, in the channel’s process also with a ProcessPoolExecutor: listener errors are logged and passed to error handlers, and the message is yielded anyway; queue errors are passed to error handlers and re-raised after the messages already popped are yielded
* BREAKING: DataProcessingChannel.process_queue() raises a StoppedListenerException if the listener is not running, and listener errors no longer propagate. Removed DataProcessingChannel._invoke_callback_and_return()
* Added AbstractChannel._pop_next(listener_id) and \_on_listener_error(listener_id, msg, exception), the two halves of deliver_next(), for subclasses that notify listeners their own way, e.g. in an executor
* BREAKING: connections are what channels identify; listeners have no id any more. Removed MessageQueueListener.id and its listener_id parameter. dispatch(), deliver_next(), wait_next(), message_stream(), DataProcessingChannel.process_queue(), before_dispatch() and error handlers take a connection id, DeadLetter.listener_id is DeadLetter.connection_id. Connection.id is also the key used by repositories, so clients can load a listener or a queue with the id they hold, e.g. to acknowledge a ReliableMessage
* BREAKING: AbstractChannel.add_listener() replaced by add_connection(), returning the Connection. register_listener() returns the Connection too. remove_listener() and get_listener() replaced by remove_connection() and get_connection(). SocketClient.remove_listener() replaced by remove_connection()
* BREAKING: channel hooks receive the Connection: on_listener_added and on_listener_removed are now on_connection_added and on_connection_removed; on_stream_start, on_stream_end, on_wait_timeout and on_error take a Connection instead of a listener
* BREAKING: MessageQueueListener.on_registered(channel, connection_id) also receives the connection id. SimpleDistributedApplicationListener signs messages with it, and dispatch_to() takes the receiver’s connection id
* BREAKING: removed InvalidListenerException: a missing connection raises an InvalidConnectionException
* ListenerRepositoryInterface and QueueRepositoryInterface are now generic on listener and queue types
* FIX: channel ids containing ‘:’ no longer mix connections of different channels, e.g. deleting channel a deleted the listeners and queues of channel a:b. ConnectionRepository percent-encodes channel ids in its keys; generated ids are unchanged
* FIX: AbstractChannel.broadcast() failed when a hook or an error handler removed a connection meanwhile
* FIX: examples/tutorial_kv_storage.py used ChannelRepositoryBuilder with an outdated signature

2.1.1

* Added InvalidConnectionException and ItemNotFound to exceptions module
* Now InMemoryRepository raises an ItemNotFound on nonexistent key

2.1.0

* General rework of persistence layer. Removed some modules and introduced repository one.

1.5.5

Added get_channel method to ChannelRepositoryInterface

1.5.4

Removed eric-redis-queues as optional dependency

1.5.3

* Added kv_constructor_params_as_dict and kv_class_absolute_path to ObjectAsKeyValuePersistenceMixin
* FIX: SimpleDistributedApplicationListener now extends MessageQueueListener

1.5.2

* BREAKING: removed SSEChannel.payload_adapter
* Added connection repository class name to SSEChannel set of values in persistence.
* Minor: removed SSEChannel.create_from_dict

1.4.1

* Minor: updated AbstractChannel and SSEChannel constructor params order

1.3.0.1

* Fixed SimpleDistributedApplicationListener.register_listener signature

1.3.0

* BREAKING AbstractChannel.open renamed to load_persisted_data
* Fixed examples

1.2.0

* BREAKING register_listener now accepts a PersistableListener

1.1.0

Full persistence support

* added PersistableListener
* added PersistableConnection

**BREAKING**

* updated ConnectionRepositoryInterface’s persistence methods, now they accept and return ConnectionRepositoryInterface instances
* AbstractChannel’s add_listener and register listener now accept PersistableListener instances

1.0.0

* Rework of persistence layer support. Factories of queues have been replaced with connections repositories
* Moved MessageQueueListener to a separate module
* Removed \_sync methods form MessageQueueListener
* Moved RepositoryError to exception module
* Prefabs dependencies were updated accordingly
* Benchmark module renamed to profile

0.7.9

* Channel and listener id generation now relies on uuid4

0.7.7

* Now SocketServer starts correspondant listener on ‘l’ command
* **BREAKING** DataProcessingChannel.process_queue and AbstractChannel.message_stream now cannot be awaited
* **BREAKING** Changed DataProcessingChannel.process_queue ‘l’ parameter changed to ‘listener’

0.7.6

Added a get all channels’ ids to sse container

0.7.5

* Removed eric redis queues references

0.7.4

* Added AbstractQueuesFactory injection support to SSEChannelContainer.add

0.7.3

* Fixed SSEChannelContainer.add and rm wrong exception thrown on no existent channel

0.7.2

* Invalid Channel or Listener Exception now yields an error message to client (no logs anymore)

0.7.0

* BREAKING: now Message’s subclasses payload properties contains original payload

0.6.5

* Fixed UniqueMessage payload property, now behaviour is similar to SignedMessage

0.6.4.1

* Changed method’s signature from Message to MessageContract

0.6.4

Breaking:

* Updated Message constructor signature

0.6.3

Breaking:

* General rework of model, if you are migrating to this version just update your namespaces accordingly
* Redis support added as extra

0.6.2

Breaking:

* Fixed property typo payload_adapter of SSEChannel
* Changed MESSAGE_TYPE_END_OF_STREAM value
* SimpleDistributedApplicationListener.on_message now requires a SignedMessage

0.6.1

* Added watch support to SocketClient
* Added payload_adapter to SSEChannel
* Added dispatch_to to SimpleDistributedApplicationListener

0.6.0.4

* Added more functionalities to SocketServer and SocketClient

0.6.0.2

* Improved logging format
* HTML documentation workflow

0.6.0

* Added SimpleDistributedApplicationListener
* ChannelContainerChannelContainer renamed to SSEChannelContainer
* Added SignedMessage entity

0.5.4.1

* Added SocketClient

0.5.3

* Restored behaviour of AbstractChannel.message_stream. Multiple streaming calls with same listener are allowed
* Added locking to queue pop

0.5.2

Fixed close stream too early in AbstractChannel.message_stream

0.5.1

AbstractChannel.message_stream raises and InvalidListenerException
if invoked more than one time with same listener

0.5.0.2

Fix: SSEChannel must accept stream_delay_seconds as constructor parameter

0.5.0

* Removed Threaded listener class
* Added DataProcessingChannel.process_queue

0.4.1.0

* Breaking: Changed DataProcessingChannel adapter to suit with SSE

0.4.0

Breaking changes:

* Rework of DataProcessingChannel, now extends AbstractChannel and its methods’ signatures have been updated
* AbstractChannel.retry_timeout_milliseconds have been moved to SSEChannel

0.3.2

* Breaking change: now ThreadPoolListener callback only accepts Message as parameter
* Fixed a concurrency bug in ThreadPoolListener
