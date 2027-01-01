<a id="the-lightweight-library-for-async-messaging-nobody-expects"></a>

# The lightweight library for async messaging nobody expects.

![coverage](https://laxertu.github.io/eric/coverage.svg)

*Installation*

* pip install eric-sse

*Versioning*

Starting from 3.0.0, the project follows [semantic versioning](https://semver.org/).

*Using an older version?*

These pages describe version 4.

* [Documentation of previous versions](https://github.com/laxertu/eric/tree/master/docs_archive)
* [Upgrading to 4.0](upgrading_4.md)

*Features*

* Send to one connection or broadcast to all of them
* Async only: what may wait for a remote backend is awaited, the rest never waits
* SSE format was adopted by design, making the library suitable for such kind of model
* Parallel message processing in an executor
* Optional persistence layer, with pluggable storage engines and a builder that wires it
* Error handlers, with Dead Letter and Reliable Queue (explicit ack) patterns
* Sockets server prefab for offline inter process communication
* Profiling decorators for queues and listeners
* Contracts: test suites to verify your own storages, queues and channels

*Possible applications*

* Message delivery mechanisms based on Server-Sent Events model
* Message queue processing (logging, event-driven mechanisms, etc)
* See [https://github.com/laxertu/eric-api](https://github.com/laxertu/eric-api), a microservice with REST and gRPC servers

*Sources*

* Home [https://github.com/laxertu/eric](https://github.com/laxertu/eric)
* Tutorials: [Tutorials](tutorials.md)
* Examples [https://github.com/laxertu/eric/tree/master/examples](https://github.com/laxertu/eric/tree/master/examples)
* How eric-api, that still uses eric-sse 3, manages its channels: [https://github.com/laxertu/eric-api/blob/master/eric_api_core/channels.py](https://github.com/laxertu/eric-api/blob/master/eric_api_core/channels.py)

*Trivia*

* Library name pretends to be a tribute to the following movie [https://en.wikipedia.org/wiki/Looking_for_Eric](https://en.wikipedia.org/wiki/Looking_for_Eric)
