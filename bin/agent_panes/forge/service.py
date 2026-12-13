"""Bounded bridge-local cache and subprocess lifetime for explicit review requests."""
import asyncio
from collections import OrderedDict
from dataclasses import asdict
import os
import time
from weakref import WeakValueDictionary

from .discovery import discover
from .providers import reviews
from .ci import enrich
from .watch import CheckoutChanged, Watches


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
    def __init__(self, runner=run, publish=None, notify=None):
        self.run = runner
        self.watches = Watches(self.lookup, publish, notify)
        self.cache = OrderedDict()
        self.locks = WeakValueDictionary()

    async def request(self, data, core):
        if data.get("version") != 1:
            raise ValueError("Unsupported forge API version.")
        if data.get("mode") == "watches":
            return dict(version=1, mode="watches", watches=self.watches.values.copy())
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
        mode = data.get("mode")
        remote = data.get("remote", "origin")
        if mode in ("watch", "unwatch"):
            try:
                root = await self.run("git", "-C", cwd, "rev-parse", "--show-toplevel")
            except asyncio.TimeoutError:
                raise ValueError("Resolving Git checkout timed out.") from None
            if not root:
                raise ValueError("No Git checkout found.")
            if mode == "unwatch":
                stopped = await self.watches.stop(root)
                return dict(version=1, mode=mode, stopped=stopped)
            cwd_for_query = root
        else:
            cwd_for_query = cwd
        result = await self.lookup(cwd_for_query, remote, host, data.get("refresh", False),
                                   ci=mode in ("ci", "watch"))
        if address is not None and (not core.ready or core.terminals.get(address, {}).get("cwd") != cwd):
            raise ValueError("Agent checkout changed. Retry hr forge.")
        if mode == "watch":
            await self.watches.start(root, remote, host, result, address)
        return dict(result, address=address, mode=mode)

    async def lookup(self, cwd, remote="origin", gitlab_host=None, refresh=False, ci=False, expected=None):
        try:
            return await asyncio.wait_for(self._lookup(cwd, remote, gitlab_host, refresh, ci, expected), 20)
        except asyncio.TimeoutError:
            raise ValueError("Review lookup timed out. Check connectivity and retry.") from None

    async def _lookup(self, cwd, remote, gitlab_host, refresh, ci, expected):
        started = time.monotonic()
        try:
            key = await discover(self.run, cwd, remote, gitlab_host)
        except ValueError as error:
            if expected:
                raise CheckoutChanged("Checkout unavailable") from error
            raise
        if expected and expected != key:
            raise CheckoutChanged("Checkout changed")
        cache_key = (key, ci)
        lock = self.locks.setdefault(cache_key, asyncio.Lock())
        async with lock:
            stamp, rows = self.cache.get(cache_key, (0, None))
            cached = rows is not None and (stamp >= started or
                                            (not refresh and time.monotonic() - stamp < 60))
            if not cached:
                rows = await reviews(self.run, key)
                if ci:
                    rows = await enrich(self.run, key, rows)
                if not any(row.get("ci", {}).get("state") == "unavailable" for row in rows):
                    self.cache[cache_key] = time.monotonic(), rows
                    self.cache.move_to_end(cache_key)
                    if len(self.cache) > 128:
                        self.cache.popitem(last=False)
                else:
                    self.cache.pop(cache_key, None)
        if (not cached or stamp >= started) and key != await discover(self.run, cwd, remote, gitlab_host):
            raise CheckoutChanged("Checkout changed during lookup. Retry hr forge.")
        return dict(version=1, **asdict(key), cached=cached, reviews=rows)
