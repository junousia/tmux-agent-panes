"""Linux picker benchmark. Run python3 -B tests/benchmark_picker.py --baseline 0a0f096."""
import argparse
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import time

from integration import test_attention


def processes(runtime):
    """Match only the isolated test server's processes, including short-lived helpers."""
    marker = os.fsencode(f"XDG_RUNTIME_DIR={runtime}")
    for path in Path("/proc").glob("[0-9]*"):
        try:
            if path.stat().st_uid != os.getuid():
                continue
            args = (path / "cmdline").read_bytes().split(b"\0")
            if os.path.basename(args[0]) == b"fzf":
                role = b"fzf"
            elif len(args) > 2 and os.path.basename(args[1]) == b"tmux-agent-panes":
                role = args[2]
            else:
                continue
            if marker in (path / "environ").read_bytes().split(b"\0"):
                yield path, role
        except OSError:
            continue


def cpu_ticks(path):
    # utime, stime, cutime and cstime. The persistent fzf parent accounts
    # for waited preview and follow helpers even between sampling points.
    fields = (path / "stat").read_text().rsplit(")", 1)[1].split()
    return sum(map(int, fields[11:15]))


def rss_kib(runtime):
    pages = 0
    for path, _ in processes(runtime):
        try:
            pages += int((path / "statm").read_text().split()[1])
        except (OSError, IndexError):
            continue
    return pages * os.sysconf("SC_PAGE_SIZE") // 1024


def benchmark(root):
    # Both versions use this checkout's identical title-churn probe and harness.
    test_attention.ROOT = root
    harness = test_attention.AttentionTest()
    try:
        harness.setUp()
        agent = harness.start_agent()
        harness.wait(lambda: "AGENT-READY" in harness.tmux("capture-pane", "-p", "-t", agent))
        harness.key(b"A")
        harness.wait_for_text(b"AGENT-READY")
        time.sleep(0.5)
        tasks = list(processes(harness.root))
        parents = {}
        for role in (b"watch", b"pick-agents", b"fzf"):
            matches = [path for path, command in tasks if command == role]
            if role == b"fzf" and not matches:
                continue  # Native dashboard runs inside pick-agents.
            if len(matches) != 1:
                raise RuntimeError(f"Expected one isolated {role!r} process, found {len(matches)}")
            parents[role.decode()] = matches[0]
        before = {name: cpu_ticks(path) for name, path in parents.items()}
        peak = rss_kib(harness.root)
        started = time.monotonic()
        harness.command(agent, "title-churn")
        while time.monotonic() - started < 6:
            peak = max(peak, rss_kib(harness.root))
            time.sleep(.05)
        seconds = time.monotonic() - started
        ticks = sum(cpu_ticks(path) - before[name] for name, path in parents.items())
        if "TITLE-CHURN-DONE" not in harness.tmux("capture-pane", "-p", "-t", agent):
            raise RuntimeError("Probe did not complete the title burst")
        return {"elapsed_seconds": round(seconds, 2),
                "cpu_seconds": round(ticks / os.sysconf("SC_CLK_TCK"), 3),
                "peak_sampled_rss_mib": round(peak / 1024, 1)}
    finally:
        harness.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", default="0a0f096")
    args = parser.parse_args()
    checkout = test_attention.ROOT
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        archive = sp.check_output(["git", "archive", args.baseline], cwd=checkout)
        sp.run(["tar", "-x", "-C", directory], input=archive, check=True)
        for label, root in (("baseline", base), ("working_tree", checkout)):
            print(json.dumps({label: benchmark(root)}), flush=True)
