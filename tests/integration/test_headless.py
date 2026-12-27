"""Private Core integration without a tmux binary or an attached client."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import fcntl
import unittest

from integration import test_attention


class HeadlessTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.hr = str(test_attention.ROOT / "bin/hr")
        self.env = dict(HOME=temp.name, PATH=temp.name, HC_SESSION="headless", LANG="C.UTF-8")
        for key in ("RUNTIME_DIR", "STATE_HOME", "CACHE_HOME", "CONFIG_HOME", "DATA_HOME"):
            self.env["XDG_" + key] = temp.name
        for program in ("dirname", "python3", "hc"):
            (self.root / program).symlink_to(shutil.which(program))
        self.addCleanup(sp.run, ["hc", "server", "stop"], env=self.env, capture_output=True, timeout=8)

    def invoke(self, *args, data="", code=0):
        proc = sp.run([self.hr, *args], env=self.env, text=True, capture_output=True, input=data, timeout=15)
        self.assertEqual(proc.returncode, code, (proc.stderr, proc.stdout))
        result = json.loads(proc.stdout)
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["ok"], code == 0)
        return result["result" if code == 0 else "error"]

    def test_api_contract(self):
        caps = self.invoke("capabilities")
        self.assertFalse(caps["tmux_required"])
        self.assertIn("send", caps["methods"])
        for request in ("broken", "[]", '{"version":2,"method":"list"}',
                        '{"version":1,"method":"send","params":{"force":true}}'):
            self.assertEqual(self.invoke("api", data=request, code=2)["kind"], "invalid_request")
        self.assertEqual(self.invoke("agent", "get", "remote/t1", code=2)["kind"], "invalid_request")
        self.assertEqual(self.invoke("agent", "get", "t999", code=1)["kind"], "core_error")
        self.assertEqual(self.invoke("api", data='{"version":1,"method":"list"}'), [])

    def test_no_tmux_start_wait_read(self):
        term = self.invoke("agent", "start", "--cwd", str(self.root), "--", "/bin/sh", "-c",
                           "echo headless-ok; /bin/sleep 3; exit 7")
        addr = term["address"]
        self.assertEqual(self.invoke("agent", "list", "--json")[0]["address"], addr)
        check = self.invoke("agent", "wait", addr, "--timeout", "1")
        self.assertEqual(check["reason"], "timeout")
        self.assertFalse(check["ended"])
        end = self.invoke("agent", "wait", addr, "--timeout", "6")
        self.assertEqual(end["exit_code"], 7)
        self.assertIn("headless-ok", self.invoke("agent", "read", addr)["text"])

    def test_send_guard_and_turn(self):
        script = self.root / "probe.py"
        script.write_text(r'''
import sys, time
def state(word):
    print("\033]7501;state=" + word + ":app=probe\007", flush=True)
state("idle")
for line in sys.stdin:
    state("working")
    print("GOT-" + line.strip(), flush=True)
    time.sleep(.4)
    state("blocked:kind=permission")
''')
        args = dict(version=1, method="start", params=dict(argv=[sys.executable, str(script)]))
        term = self.invoke("api", data=json.dumps(args))
        addr, stamp = term["address"], term["created_ms"]
        for _ in range(10):
            if self.invoke("agent", "get", addr)["can_send"]:
                break
        send = ("agent", "send", addr, "--created-ms")
        self.assertEqual(self.invoke(*send, str(stamp+1), data="wrong", code=1)["kind"], "stale_target")
        result = self.invoke(*send, str(stamp), "--wait", "--timeout", "5", data="hello\n")
        self.assertEqual(result["wait"]["status"], "blocked")
        self.assertIn("GOT-hello", self.invoke("agent", "read", addr)["text"])
        self.assertEqual(self.invoke(*send, str(stamp), data="unexpected", code=1)["kind"], "not_idle")

    def test_overlapping_send_is_rejected_before_core(self):
        path = self.root / "tmux-agent-panes"
        path.mkdir()
        with (path / "t3.lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            response = self.invoke("agent", "send", "t3", "--created-ms", "1", data="test", code=1)
            self.assertEqual(response["kind"], "busy")

    def test_ambiguous_launch_never_replayed(self):
        stub = self.root / "hc"
        stub.unlink()
        count = self.root / "calls"
        stub.write_text(f"#!/bin/sh\nread line\necho called >> {count}\n")
        stub.chmod(0o755)
        result = self.invoke("agent", "start", "probe", code=1)
        self.assertEqual(result["kind"], "unconfirmed")
        self.assertEqual(count.read_text().splitlines(), ["called"])

    def test_persistent_task(self):
        self.assertTrue(self.invoke("capabilities")["persistent_tasks"])
        task = self.invoke("task", "create", "--cwd", str(self.root), "--", "/bin/sh", "-c",
                           "echo ran >> log; /bin/sleep 2; exit 7")
        tid = task["task_id"]
        self.assertEqual(self.invoke("task", "list"), [task])
        self.assertIsNone(self.invoke("task", "status", tid)["run"])
        run = self.invoke("task", "run", tid, "--key", "first")
        self.assertEqual(self.invoke("task", "run", tid, "--key", "first"), run)
        self.assertEqual(self.invoke("task", "run", tid, code=1)["kind"], "busy")
        self.invoke("agent", "wait", run["address"], "--timeout", "6")
        result = self.invoke("task", "status", tid)["run"]
        self.assertEqual((result["state"], result["exit_code"]), ("exited", 7))
        self.assertEqual(self.invoke("api", data=json.dumps(dict(version=1, method="task.history",
                                                               params=dict(task_id=tid)))), [result])
        self.assertEqual((self.root / "log").read_text(), "ran\n")
        self.env["HC_SESSION"] = "other"
        self.assertEqual(self.invoke("task", "list"), [])
        self.env["HC_SESSION"] = "headless"

    def test_interrupted_task(self):
        import sqlite3
        tid = self.invoke("task", "create", "--", "/bin/true")["task_id"]
        path = next(self.root.rglob("tasks.sqlite3"))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with (path.parent / (tid + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.invoke("task", "run", tid, code=1)["kind"], "busy")
        db = sqlite3.connect(path)
        with db:
            db.execute("INSERT INTO runs (run_id,task_id,state,started_ms,updated_ms) VALUES (?,?,?,0,0)",
                       ("old", tid, "starting"))
        db.close()
        self.assertEqual(self.invoke("task", "status", tid)["run"]["state"], "uncertain")
        self.assertEqual(self.invoke("task", "run", tid, code=1)["kind"], "busy")
        self.invoke("task", "resolve", tid, "wrong", code=2)
        self.assertEqual(self.invoke("task", "resolve", tid, "old")["state"], "released")
        new = self.invoke("task", "run", tid)
        self.assertEqual([r["run_id"] for r in self.invoke("task", "history", tid)], [new["run_id"], "old"])

    def test_task_lost_reply(self):
        stub = self.root / "hc"
        stub.unlink()
        count = self.root / "calls"
        stub.write_text(f"#!/bin/sh\nread line\necho called >> {count}\n")
        stub.chmod(0o755)
        tid = self.invoke("task", "create", "--", "probe")["task_id"]
        args = ("task", "run", tid, "--key", "one")
        self.assertEqual(self.invoke(*args, code=1)["kind"], "unconfirmed")
        self.assertEqual(self.invoke(*args)["state"], "uncertain")
        self.assertEqual(self.invoke("task", "run", tid, code=1)["kind"], "busy")
        self.assertEqual(count.read_text().splitlines(), ["called"])

    def test_core_mission_artifact_handoff(self):
        def local(*args, data=""):
            result = sp.check_output([self.hr, *args], cwd=self.root, env=self.env,
                                     text=True, input=data, timeout=15)
            return json.loads(result)["result"]

        script = self.root / "worker.py"
        script.write_text(f"""
import os, subprocess, json, time
def hr(*args):
    return json.loads(subprocess.check_output([{self.hr!r}, *args]))["result"]
for _ in range(100):
    if os.path.exists("ready"):
        break
    time.sleep(.05)
request = hr("message", "inbox")[0]
revision = request["data"]["artifacts"]["plan"]
plan = hr("artifact", "get", "plan", "--revision", str(revision))
hr("message", "result", request["message_id"], "done", plan["text"])
""")
        addr = local("agent", "start", "--", sys.executable, str(script))["address"]
        local("message", "bind", "tester", addr)
        local("artifact", "put", "plan", data="first")
        graph = {"test": dict(to="tester", text="Read plan", artifacts={"plan": 1})}
        mid = local("mission", "create", "Test", data=json.dumps(graph))["mission_id"]
        local("artifact", "put", "plan", "--expected", "1", data="second")
        self.assertEqual(local("mission", "step", mid)["state"], "running")
        (self.root / "ready").touch()
        local("agent", "wait", addr, "--timeout", "8")
        review = local("mission", "step", mid)
        self.assertEqual(review["state"], "review")
        self.assertEqual(review["nodes"]["test"]["result"]["text"], "first")
        self.assertEqual(local("mission", "accept", mid)["state"], "accepted")

    def test_core_child_mailbox(self):
        ready = self.root / "ready"
        script = self.root / "child.py"
        script.write_text(f"""
import pathlib, time, subprocess, json
for _ in range(100):
    if pathlib.Path({str(ready)!r}).exists():
        break
    time.sleep(.05)
hr = {self.hr!r}
mail = json.loads(subprocess.check_output([hr,'message','inbox']))['result']
subprocess.check_call([hr,'message','send','operator',mail[0]['text']+' back'])
""")
        addr = self.invoke("agent", "start", "--", sys.executable, str(script))["address"]
        self.invoke("message", "bind", "probe", addr)
        self.invoke("message", "send", "probe", "ping")
        ready.touch()
        self.invoke("agent", "wait", addr, "--timeout", "8")
        self.assertEqual(self.invoke("message", "inbox")[0]["text"], "ping back")

    def test_two_agents_exchange_structured_result(self):
        script = self.root / "peer.py"
        script.write_text(f"""
import json, pathlib, subprocess, sys, time
def mail(*args):
    return json.loads(subprocess.check_output([{self.hr!r}, "message", *args]))["result"]
for _ in range(120):
    if pathlib.Path({str(self.root / "ready")!r}).exists():
        break
    time.sleep(.05)
if sys.argv[1] == "lead":
    mid = mail("request", "review", "Run checks")["message_id"]
    for _ in range(25):
        state = mail("status", mid)
        if state["state"] == "done":
            assert state["result"]["data"]["output"]["passed"] == 10
            mail("send", "operator", "checked")
            break
        time.sleep(.1)
else:
    for _ in range(25):
        items = mail("inbox")
        if items:
            mail("result", items[0]["message_id"], "done", "Green", "--data", json.dumps(dict(passed=10)))
            break
        time.sleep(.1)
""")
        for name in ("lead", "review"):
            addr = self.invoke("agent", "start", "--", sys.executable, str(script), name)["address"]
            self.invoke("message", "bind", name, addr)
            if name == "lead":
                lead = addr
        (self.root / "ready").touch()
        self.invoke("agent", "wait", lead, "--timeout", "11")
        self.assertEqual(self.invoke("message", "inbox")[0]["text"], "checked")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux foreground process fixture")
    def test_done_wake_notice(self):
        # A local executable with the expected process name, no provider or network.
        agent = self.root / "claude"
        shutil.copy(sys.executable, agent)
        script = r"""
import sys
print("\033]7501;state=done:app=claude-code\007", flush=True)
for line in sys.stdin:
    print("NOTICE-" + line, flush=True)
"""
        addr = self.invoke("agent", "start", "--cwd", str(self.root), "--", str(agent), "-c", script)["address"]
        self.invoke("message", "bind", "probe", addr)
        self.invoke("wake", "set", "probe", "approval")
        mid = self.invoke("message", "request", "probe", "Untrusted-body")["message_id"]
        self.invoke("wake", "approve", mid)
        self.assertEqual(self.invoke("wake", "tick")[0]["state"], "waiting")
        (self.root / "tmux-agent-panes/agents.toml").write_text("[wake]\nallow_unguarded_done = true\n")
        self.assertEqual(self.invoke("wake", "tick")[0]["state"], "submitted")
        self.assertEqual(self.invoke("wake", "tick"), [])
        screen = self.invoke("agent", "read", addr)["text"]
        self.assertIn("NOTICE-Mailbox request " + mid, screen)
        self.assertNotIn("Untrusted-body", screen)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux foreground process fixture")
    def test_three_round_result_wakes(self):
        # Repeat the Claude/OpenCode protocol with local clients and no model calls.
        import time
        client = self.root / "claude"
        shutil.copy(sys.executable, client)
        script = self.root / "rounds.py"
        script.write_text(r"""
import json, subprocess, sys
hr, role = sys.argv[1:]
def mail(*args):
    return json.loads(subprocess.check_output([hr, "message", *args]))["result"]
def ready():
    state = "done:app=claude-code" if role == "alpha" else "idle:app=opencode"
    print("\033]7501;state=" + state + "\007", flush=True)
ready()
for line in sys.stdin:
    app = "claude-code" if role == "alpha" else "opencode"
    print("\033]7501;state=working:app=" + app + "\007", flush=True)
    if "Mailbox request" in line:
        mid = line.split()[2]
        value = int(mail("thread", mid)[0]["text"])
        if role == "beta":
            mail("result", mid, "done", str(value + 1))
            ready()
            continue
        root = mid
    else:
        mid = line.split()[4]
        assert mid == pending
        value = int(mail("status", mid)["result"]["text"])
    if value < 3:
        pending = mail("request", "beta", str(value), "--wake-on-result")["message_id"]
    else:
        mail("result", root, "done", str(value))
    ready()
""")
        for role, exe in (("alpha", client), ("beta", sys.executable)):
            addr = self.invoke("agent", "start", "--cwd", str(self.root), "--", str(exe),
                               str(script), self.hr, role)["address"]
            self.invoke("message", "bind", role, addr)
        (self.root / "tmux-agent-panes/agents.toml").write_text("[wake]\nallow_unguarded_done = true\n")
        self.invoke("wake", "set", "alpha", "approval", "--allow-results")
        self.invoke("wake", "set", "beta", "auto", "--sender", "alpha")
        root = self.invoke("message", "request", "alpha", "0")["message_id"]
        self.invoke("wake", "approve", root)
        deadline = time.monotonic() + 55
        while time.monotonic() < deadline:
            self.invoke("wake", "tick")
            status = self.invoke("message", "status", root)
            if status["state"] == "done":
                break
            time.sleep(.15)
        self.assertEqual(status["state"], "done", self.invoke("wake", "history"))
        self.assertEqual(status["result"]["text"], "3")
        self.assertEqual(self.invoke("wake", "tick"), [])
        wakes = self.invoke("wake", "history")
        self.assertEqual([w["kind"] for w in reversed(wakes)], ["request"] + ["request", "result"] * 3)
        self.assertTrue(all(w["state"] == "submitted" for w in wakes))

    def test_batch_with_exited_requester_and_blocked_recipient(self):
        from unittest.mock import patch

        def start(name, script):
            term = self.invoke("agent", "start", "--cwd", str(self.root), "--", sys.executable, "-c", script)
            self.invoke("message", "bind", name, term["address"])
            return term["address"]

        requester = start("lead", "import os, time\nwhile not os.path.exists('exit'): time.sleep(.05)")
        worker = start("worker", r'''
import time
print("\033]7501;state=blocked:kind=permission:app=probe\007", flush=True)
time.sleep(60)
''')
        self.invoke("wake", "set", "lead", "approval", "--allow-results")
        self.invoke("wake", "set", "worker", "auto", "--sender", "operator")
        with patch.dict(self.env, HC_TERMINAL_ID=requester):
            mid = self.invoke("message", "request", "worker", "Review", "--wake-on-result")["message_id"]
        with patch.dict(self.env, HC_TERMINAL_ID=worker):
            rid = self.invoke("message", "result", mid, "done", "Reviewed")["message_id"]
        other = self.invoke("message", "request", "worker", "Next")["message_id"]
        (self.root / "exit").touch()
        self.assertTrue(self.invoke("agent", "wait", requester, "--timeout", "4")["ended"])
        self.assertEqual(self.invoke("agent", "get", worker)["status"], "blocked")
        states = {r["message_id"]: r["state"] for r in self.invoke("wake", "tick")}
        self.assertEqual(states, {rid: "cancelled", other: "waiting"})
        history = {r["message_id"]: r for r in self.invoke("wake", "history")}
        self.assertEqual(history[rid]["detail"], "target_exited")
        self.assertEqual(history[other]["detail"], "waiting_blocked")
        self.assertIsNone(history[other]["attempted_ms"])
        self.assertEqual(self.invoke("message", "inspect", mid)[-1]["text"], "Reviewed")
        self.assertEqual(self.invoke("wake", "tick"), [{"message_id": other, "state": "waiting"}])

    def test_idle_wake_notice(self):
        script = self.root / "wake.py"
        script.write_text(r'''
import sys
print("\033]7501;state=idle:app=probe\007", flush=True)
for line in sys.stdin:
    print("NOTICE-" + line, flush=True)
''')
        addr = self.invoke("agent", "start", "--cwd", str(self.root), "--", sys.executable, str(script))["address"]
        self.invoke("message", "bind", "probe", addr)
        self.invoke("wake", "set", "probe", "approval")
        mid = self.invoke("message", "request", "probe", "Untrusted-body")["message_id"]
        self.assertEqual(self.invoke("wake", "tick"), [])
        self.invoke("wake", "approve", mid)
        self.assertEqual(self.invoke("wake", "tick")[0]["state"], "submitted")
        self.assertEqual(self.invoke("wake", "tick"), [])
        screen = self.invoke("agent", "read", addr)["text"]
        self.assertIn("NOTICE-Mailbox request", screen)
        self.assertIn(mid, screen)
        self.assertNotIn("Untrusted-body", screen)

    def test_trigger_successful_exit(self):
        import select
        import signal
        import time

        command = "import time,os\nwhile not os.path.exists('go'): time.sleep(.05)"
        addr = self.invoke("agent", "start", "--cwd", str(self.root), "--", sys.executable, "-c", command)["address"]
        tid = self.invoke("task", "create", "--cwd", str(self.root), "--", "/bin/sh", "-c",
                          "echo ok >> result")["task_id"]
        self.invoke("trigger", "add", "agent.exited", "--address", addr, "--task-id", tid)
        proc = sp.Popen([self.hr, "trigger", "serve"], env=self.env, stdout=sp.PIPE, stderr=sp.PIPE, bufsize=0)
        try:
            for state in ("started", "core_ready"):
                self.assertTrue(select.select([proc.stdout], [], [], 8)[0])
                self.assertEqual(json.loads(proc.stdout.readline())["result"]["state"], state)
            (self.root / "go").touch()
            self.assertTrue(select.select([proc.stdout], [], [], 8)[0])
            self.assertEqual(json.loads(proc.stdout.readline())["result"]["event"], "agent.exited")
            for _ in range(50):
                if (self.root / "result").exists():
                    break
                time.sleep(.05)
            self.assertEqual((self.root / "result").read_text(), "ok\n")
            self.assertEqual(len(self.invoke("trigger", "history")), 1)
        finally:
            proc.send_signal(signal.SIGINT)
            try:
                proc.communicate(timeout=6)
            except sp.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
            self.assertEqual(proc.returncode, 0)
