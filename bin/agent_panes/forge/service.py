"""Bounded bridge-local cache and subprocess lifetime for explicit review requests."""
import asyncio
from collections import OrderedDict
from dataclasses import asdict
import os
import time
from weakref import WeakValueDictionary

from .discovery import discover
from .providers import reviews


async def run(*args):
    env = dict(os.environ, GH_PROMPT_DISABLED="1", GIT_TERMINAL_PROMPT="0", NO_COLOR="1",
               GLAB_NO_UPDATE_NOTIFIER="1", GH_NO_UPDATE_NOTIFIER="1")
    # An inherited Git hook environment must not override the selected worktree.
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE"):
        env.pop(name, None)
    try:
        process = await asyncio.create_subprocess_exec(
            *args, cwd="/", env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        raise ValueError(f"Cannot run {args[0]}. Check the tmux server PATH.") from None
    try:
        output, _ = await asyncio.wait_for(process.communicate(), 7)
    finally:
        if process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
    return output.decode(errors="replace").strip() if process.returncode == 0 else None


class Forge:
    def __init__(self, runner=run):
        self.run = runner
        self.cache = OrderedDict()
        self.locks = WeakValueDictionary()

    async def request(self, data, core):
        if data.get("version") != 1:
            raise ValueError("Unsupported forge API version.")
        address = data.get("address")
        if address is not None:
            if not isinstance(address, str) or not core.ready or address not in core.terminals:
                raise ValueError("Agent unavailable. Check hr list and retry.")
            cwd = core.terminals[address].get("cwd")
        else:
            cwd = data.get("cwd")
        host = data.get("gitlab_host")
        if not isinstance(cwd, str) or not os.path.isabs(cwd) or (host is not None and not isinstance(host, str)):
            raise ValueError("Invalid checkout or GitLab host.")
        result = await self.lookup(cwd, data.get("remote", "origin"), host, data.get("refresh", False))
        if address is not None and (not core.ready or core.terminals.get(address, {}).get("cwd") != cwd):
            raise ValueError("Agent checkout changed. Retry hr forge.")
        return dict(result, address=address)

    async def lookup(self, cwd, remote="origin", gitlab_host=None, refresh=False):
        try:
            return await asyncio.wait_for(self._lookup(cwd, remote, gitlab_host, refresh), 20)
        except asyncio.TimeoutError:
            raise ValueError("Review lookup timed out. Check connectivity and retry.") from None

    async def _lookup(self, cwd, remote, gitlab_host, refresh):
        started = time.monotonic()
        key = await discover(self.run, cwd, remote, gitlab_host)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            stamp, rows = self.cache.get(key, (0, None))
            cached = rows is not None and (stamp >= started or
                                            (not refresh and time.monotonic() - stamp < 60))
            if not cached:
                rows = await reviews(self.run, key)
                self.cache[key] = time.monotonic(), rows
                self.cache.move_to_end(key)
                if len(self.cache) > 128:
                    self.cache.popitem(last=False)
        if (not cached or stamp >= started) and key != await discover(self.run, cwd, remote, gitlab_host):
            raise ValueError("Checkout changed during lookup. Retry hr forge.")
        return dict(version=1, **asdict(key), cached=cached, reviews=rows)
