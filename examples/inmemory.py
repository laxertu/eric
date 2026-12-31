"""
A demo of full in memory usage of library
"""

import asyncio

from eric_sse.message import Message
from eric_sse.prefabs import SSEChannel

channel = SSEChannel()
connection = channel.add_connection()

async def main():
    await channel.dispatch(connection.id, Message(msg_type='test1', msg_payload='hi there'))
    await channel.dispatch(connection.id, Message(msg_type='test2', msg_payload='hi there!'))
    await channel.dispatch(connection.id, Message(msg_type='test3', msg_payload='hi there!!'))

    input('Starting Press Enter to start stream and Ctrl+C to stop')

    try:
        async for sse_event in channel.message_stream(connection.id):
            print(f'Received message: {sse_event}')
    except KeyboardInterrupt:
        exit(0)

if __name__ == '__main__':

    asyncio.run(main())


