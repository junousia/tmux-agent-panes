"""Run with python3 -B tests/benchmark_wake.py. Uses a scratch ledger and simulated busy agents."""
import asyncio
import json
import os
import statistics
import tempfile
import time
from unittest.mock import patch

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from agent_panes.communication import mailbox
from agent_panes.communication import wake
from agent_panes.communication import wake_policy
from agent_panes.storage.task_store import ledger


async def sample(size, repeats=30):
    with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, XDG_STATE_HOME=root):
        os.environ.pop("HC_TERMINAL_ID", None)
        terms = []
        calls = 0

        async def fake(method, params):
            nonlocal calls
            calls += 1
            if method == "list":
                return terms
            assert method == "get"
            return next(t for t in terms if t["address"] == params["address"])

        with ledger(mailbox=True) as store:
            db = store.db
            with db:
                for index in range(size):
                    name = f"worker{index}"
                    term = dict(address=f"t{index}", created_ms=index, state="live", can_send=False)
                    terms.append(term)
                    mailbox.bind(db, "bind", dict(name=name), term)
                    wake_policy.configure(db, dict(name=name, sender="operator", mode="auto"))
                    mailbox.deliver(db, "operator", name, "Review", "request")
        durations = []
        start = time.process_time()
        for _ in range(repeats):
            before = time.perf_counter()
            result = await wake.dispatch("tick", {}, fake)
            durations.append((time.perf_counter() - before) * 1000)
            assert len(result) == size and all(r["state"] == "waiting" for r in result)
        return dict(agents=size, calls_per_tick=calls/repeats, median_ms=round(statistics.median(durations), 3),
                    p95_ms=round(sorted(durations)[int(.95*(repeats-1))], 3),
                    cpu_ms=round((time.process_time()-start)*1000/repeats, 3))


if __name__ == "__main__":
    for size in (0, 1, 10, 50):
        print(json.dumps(asyncio.run(sample(size))))
