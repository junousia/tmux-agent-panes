"""Serialized Core requests on a connection separate from the event stream."""
import asyncio
import json
import subprocess as sp

from agent_panes import LINE_LIMIT
from agent_panes.shared.process import stop_process


class CoreRejected(ValueError):
    """Core returned a definitive RPC error response."""


class CoreRPC:
    def __init__(self):
        self.process = None
        self.lock = asyncio.Lock()
        self.next_id = 0

    async def close(self):
        if self.process is not None:
            process, self.process = self.process, None
            await stop_process(process)

    async def call(self, method, params, *, before_write=None, reply_timeout=10):
        async with self.lock:
            if self.process is None or self.process.returncode is not None:
                self.process = await asyncio.create_subprocess_exec(
                    "hc", "connect", stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                    limit=LINE_LIMIT)
            if before_write:
                before_write()
            self.next_id += 1
            request = json.dumps({"jsonrpc": "2.0", "id": self.next_id,
                                  "method": method, "params": params}).encode() + b"\n"
            try:
                self.process.stdin.write(request)
                await asyncio.wait_for(self.process.stdin.drain(), 5)
                line = await asyncio.wait_for(self.process.stdout.readline(), reply_timeout)
                reply = json.loads(line)
                if (not isinstance(reply, dict) or reply.get("id") != self.next_id
                        or ("result" not in reply and "error" not in reply)):
                    raise ValueError("unexpected Core RPC response")
            except (OSError, ValueError, asyncio.TimeoutError) as error:
                await self.close()
                raise ValueError(f"{method} failed to get a Core reply. Check Agents before retrying.") from error
            if "error" in reply:
                raise CoreRejected(reply["error"]["message"])
            return reply["result"]
