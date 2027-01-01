<a id="the-lightweight-library-for-async-messaging-nobody-expects"></a>

# The lightweight library for async messaging nobody expects.

![coverage](https://laxertu.github.io/eric/coverage.svg)

*Installation*

pip install eric-sse

*Versioning*

Starting from 3.0.0, the project follows [semantic versioning](https://semver.org/).

*Using an older version?*

* [Documentation of previous versions](https://github.com/laxertu/eric/tree/master/docs_archive)
* [Upgrading to 4.0](https://laxertu.github.io/eric/upgrading_4.html)

*Related packages*

They don't support eric-sse 4 yet: with them, stay on `eric-sse<4`. All of them work on Python 3.10 to 3.14.

* https://pypi.org/project/eric-redis-queues/ Redis integration
* https://pypi.org/project/eric-api/ SSE messaging microservice, with REST (FastApi) and gRPC servers

*Features*

* Send to one connection or broadcast to all of them
* Async only: what may wait for a remote backend is awaited, the rest never waits
* SSE format was adopted by design, making the library suitable for such kind of model
* Parallel message processing in an executor
* Optional persistence layer, with pluggable storage engines and a builder that wires it
* Error handlers, with Dead Letter and Reliable Queue (explicit ack) patterns
* Sockets server prefab for offline inter process communication
* Profiling decorators for queues and listeners
* Contracts for [integration tests](https://laxertu.github.io/eric/howto_repository.html): a collection of test suites to verify your own storages, queues and channels

*Possible applications*

* Message delivery mechanisms based on Server-Sent Events model
* Message queue processing (logging, ETL, http based notification systems, etc)

*Documentation*

* Reference https://laxertu.github.io/eric/docs.html
* Tutorials https://laxertu.github.io/eric/tutorials.html
* A good example of usage, with eric-sse 3, is how eric-api manages its channels: https://github.com/laxertu/eric-api/blob/master/eric_api_core/channels.py
* Some more examples of other usages of the library: https://github.com/laxertu/eric/tree/master/examples


*Trivia*

* Library name pretends to be a tribute to the following movie [https://en.wikipedia.org/wiki/Looking_for_Eric](https://en.wikipedia.org/wiki/Looking_for_Eric)
