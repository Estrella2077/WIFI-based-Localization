from __future__ import annotations

import asyncio
import signal
from contextlib import suppress


LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 1883
TARGET_HOST = "127.0.0.1"
TARGET_PORT = 1883


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await reader.read(4096)
            if not data:
                break
            writer.write(data)
            await writer.drain()
    finally:
        with suppress(Exception):
            writer.close()
            await writer.wait_closed()


async def handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
) -> None:
    target_reader, target_writer = await asyncio.open_connection(TARGET_HOST, TARGET_PORT)
    await asyncio.gather(
        pipe(client_reader, target_writer),
        pipe(target_reader, client_writer),
    )


async def main() -> None:
    server = await asyncio.start_server(handle_client, LISTEN_HOST, LISTEN_PORT)
    sockets = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
    print(f"MQTT TCP proxy listening on {sockets}, forwarding to {TARGET_HOST}:{TARGET_PORT}", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    with suppress(NotImplementedError):
        signal.signal(signal.SIGINT, signal.SIG_DFL)
    asyncio.run(main())
