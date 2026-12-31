"""
Dispatches 10000 messages to one listener of a channel built with ChannelRepositoryBuilder defaults
(in-memory storage and queues), then delivers them all.

Needs the optional benchmark dependencies: ``poetry install --with benchmark``. Then run it with pyperformance,
that creates its own virtual environment in ./venv::

    poetry run pyperformance run --manifest benchmarks/MANIFEST -o results.json

or directly with pyperf::

    poetry run python benchmarks/bm_builder_dispatch/run_benchmark.py
"""
import asyncio
import sys
from pathlib import Path

import pyperf

# Benchmarks the working tree, also inside the virtual environment pyperformance creates
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from eric_sse.builder import ChannelRepositoryBuilder  # noqa: E402
from eric_sse.message import Message  # noqa: E402
from eric_sse.prefabs import SSEChannel  # noqa: E402

MESSAGES = 10_000


async def dispatch_and_deliver(loops: int) -> float:
    elapsed = 0.0
    msg = Message(msg_type='test', msg_payload={'value': 42})
    for _ in range(loops):
        channel = ChannelRepositoryBuilder(SSEChannel).build().create({})
        connection = channel.add_connection()
        connection.listener.start()

        start = pyperf.perf_counter()
        for _ in range(MESSAGES):
            await channel.dispatch(connection.id, msg)
        for _ in range(MESSAGES):
            await channel.wait_next(connection.id, 0)
        elapsed += pyperf.perf_counter() - start
    return elapsed


if __name__ == '__main__':
    runner = pyperf.Runner()
    runner.metadata['description'] = f'Builder defaults: dispatch and deliver {MESSAGES} messages to one connection'
    runner.bench_time_func('builder_dispatch', lambda loops: asyncio.run(dispatch_and_deliver(loops)))
