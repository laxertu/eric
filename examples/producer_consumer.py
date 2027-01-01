"""
An example oh use of DataProcessingChannel usage
"""

import asyncio

from random import uniform
from time import sleep
from eric_sse import get_logger
from eric_sse.entities import MESSAGE_TYPE_CLOSED
from eric_sse.message import SignedMessage
from eric_sse.prefabs import DataProcessingChannel, DataProcessingListener

logger = get_logger()

class Producer:

    @staticmethod
    async def produce_num(c: DataProcessingChannel[SignedMessage, SignedMessage], connection_id: str, num: int):
        for i in range(0, num):
            await c.dispatch(connection_id, SignedMessage(msg_type='counter', msg_payload=i, sender_id='producer'))
        await c.dispatch(connection_id, SignedMessage(msg_type=MESSAGE_TYPE_CLOSED, sender_id='producer'))


class Consumer(DataProcessingListener[SignedMessage]):
    # Runs in a worker thread, so it can block
    def process(self, msg: SignedMessage) -> None:
        sleep(uniform(0, 1))
        logger.info(f"Received {msg.type}: {msg.payload}")

class MyChannel(DataProcessingChannel[SignedMessage, SignedMessage]):

    def adapt(self, msg: SignedMessage) -> dict:
        return {'sender_id': msg.sender_id, 'payload': msg.payload}

async def main():
    # Here you can control message deliver frequency and max workers num
    channel = MyChannel(stream_delay_seconds=0, max_workers=6)


    listener = Consumer()
    connection = channel.register_listener(listener)

    await Producer.produce_num(c=channel, connection_id=connection.id, num=20)

    listener.start()
    async for m in channel.process_queue(connection.id):
        print(m)

asyncio.run(main())
