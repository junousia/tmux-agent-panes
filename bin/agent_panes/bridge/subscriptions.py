"""Versioned snapshot streams on the bridge's private Unix socket."""
import asyncio
import json
import time

from agent_panes import LINE_LIMIT
from agent_panes.shared.ipc import socket_path


PICKER_API = 1
INBOX_STREAM = 1
MIN_INTERVAL = 0.5


class Subscription:
    """One producer per listener. Slow readers skip intermediate revisions."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.subscribers = 0
        self.frames = 0

    async def serve(self, reader, writer, version):
        if version != self.version:
            raise ValueError("Unsupported subscription version")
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

    async def write_frame(self, writer, result):
        frame = {"version": self.version, "result": result}
        writer.write(json.dumps(frame).encode() + b"\n")
        try:
            await asyncio.wait_for(writer.drain(), 5)
        except asyncio.TimeoutError:
            writer.transport.abort()
            return False
        self.frames += 1
        return True


class PickerFeed(Subscription):
    version = PICKER_API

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
            if not await self.write_frame(writer, snapshot):
                return
            next_frame = time.monotonic() + MIN_INTERVAL


class InboxFeed(Subscription):
    """Send wakeups only. Clients always read the current view by item ID."""

    version = INBOX_STREAM

    def __init__(self, bridge):
        super().__init__(bridge)
        self.listeners = set()

    def invalidate(self):
        for listener in self.listeners:
            listener.set()

    async def send(self, writer):
        changed = asyncio.Event()
        self.listeners.add(changed)
        try:
            changed.set()
            while not self.bridge.stopping.is_set():
                await changed.wait()
                if self.bridge.stopping.is_set():
                    return
                changed.clear()
                if not await self.write_frame(writer, True):
                    return
                await asyncio.sleep(MIN_INTERVAL)
        finally:
            self.listeners.discard(changed)


def picker_snapshots(path):
    return snapshots(path, "subscribe-picker", PICKER_API)


async def snapshots(path, method, version):
    """Reconnect with a complete snapshot, even if the new revision repeats."""
    while True:
        try:
            if not path:
                raise ConnectionError
            reader, writer = await asyncio.open_unix_connection(path, limit=LINE_LIMIT)
            try:
                request = {"method": method, "version": version}
                writer.write(json.dumps(request).encode() + b"\n")
                await writer.drain()
                while True:
                    line = await reader.readline()
                    if not line:
                        break
                    frame = json.loads(line)
                    if frame.get("version") != version:
                        raise ValueError("Unsupported subscription version")
                    yield frame["result"]
            finally:
                writer.close()
                await writer.wait_closed()
        except (OSError, ValueError):
            pass
        await asyncio.sleep(1)
        path = socket_path()
