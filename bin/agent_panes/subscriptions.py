"""Versioned snapshot streams on the bridge's private Unix socket."""
import asyncio
import json
import time

from . import LINE_LIMIT
from .ipc import socket_path


PICKER_API = 1
MIN_INTERVAL = 0.5


class PickerFeed:
    """One producer per listener. Slow readers skip intermediate revisions."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.subscribers = 0
        self.frames = 0

    async def serve(self, reader, writer, version):
        if version != PICKER_API:
            raise ValueError("Unsupported picker subscription version")
        self.subscribers += 1
        # The subscriber sends no more requests. EOF cancels an idle wait.
        tasks = (asyncio.create_task(self.send(writer)), asyncio.create_task(reader.read(1)))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self.subscribers -= 1

    async def send(self, writer):
        bridge = self.bridge
        revision = None
        next_frame = 0
        while not bridge.stopping.is_set():
            async with bridge.changed:
                await bridge.changed.wait_for(
                    lambda: bridge.stopping.is_set() or bridge.revision != revision)
            if bridge.stopping.is_set():
                return
            delay = next_frame - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            if bridge.stopping.is_set():
                return
            snapshot = await bridge.snapshot()
            revision = snapshot["revision"]
            frame = {"version": PICKER_API, "result": snapshot}
            writer.write(json.dumps(frame).encode() + b"\n")
            try:
                await asyncio.wait_for(writer.drain(), 5)
            except asyncio.TimeoutError:
                # A non-reading client must not hold up bridge replacement.
                writer.transport.abort()
                return
            self.frames += 1
            next_frame = time.monotonic() + MIN_INTERVAL


async def picker_snapshots(path):
    """Reconnect with a complete snapshot, even if the new revision repeats."""
    while True:
        try:
            if not path:
                raise ConnectionError
            reader, writer = await asyncio.open_unix_connection(path, limit=LINE_LIMIT)
            try:
                request = {"method": "subscribe-picker", "version": PICKER_API}
                writer.write(json.dumps(request).encode() + b"\n")
                await writer.drain()
                while True:
                    line = await reader.readline()
                    if not line:
                        break
                    frame = json.loads(line)
                    if frame.get("version") != PICKER_API:
                        raise ValueError("Unsupported picker subscription version")
                    yield frame["result"]
            finally:
                writer.close()
                await writer.wait_closed()
        except (OSError, ValueError):
            pass
        await asyncio.sleep(1)
        path = socket_path()
