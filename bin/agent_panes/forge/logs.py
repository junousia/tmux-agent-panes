"""Read-only, bounded job inspection for the exact run observed by a watch."""
import asyncio
from collections import OrderedDict
import os
import re
from urllib.parse import quote


MAX_BYTES = 65536
MAX_LINES = 200
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\n]*(?:\x07|\x1b\\|$))")
SECRET = re.compile(
    r"(?i)(?:(?<![\w.-])[\w.-]{0,100}(?:token|secret|password|passwd|api[_-]?key|authorization|cookie|private[_-]?key)"
    r"[\x22']?\s*[:=]|\bbearer\s+|-----BEGIN .*PRIVATE KEY-----).*")
TOKEN = re.compile(r"(?:gh[pousr]_|github_pat_|glpat-|AKIA|eyJ)[\w.=-]{8,}|https?://[^/\s]+@")
URL_ID = re.compile(r"/actions/runs/[0-9]+/(?:attempts/[0-9]+/)?job/([0-9]+)")


def github_id(key, check):
    prefix = f"https://{key.host}/{key.project}"
    link = (check.get("detailsUrl") or "").split("?", 1)[0].split("#", 1)[0]
    if link[:len(prefix)].lower() == prefix.lower():
        match = URL_ID.fullmatch(link[len(prefix):])
        if match:
            return int(match[1])


def sanitize(data, truncated=False):
    lines = data.decode("utf-8", "replace").splitlines()
    if truncated and lines:
        lines.pop(0)
    result = []
    private = False
    for raw in lines:
        line = "".join(c for c in ANSI.sub("", raw.expandtabs(4)) if c.isprintable())
        if "-----BEGIN " in line and "PRIVATE KEY-----" in line:
            private = True
        if private:
            if "-----END " in line and "PRIVATE KEY-----" in line:
                private = False
            line = "[redacted]"
        line = TOKEN.sub("[redacted]", SECRET.sub("[redacted]", line))
        result.append(line[:2000])
    return result[-MAX_LINES:]


async def download(tool, host, endpoint, *, document=False):
    env = dict(os.environ, GH_PROMPT_DISABLED="1", NO_COLOR="1", GH_NO_UPDATE_NOTIFIER="1",
               GLAB_NO_UPDATE_NOTIFIER="1")
    try:
        proc = await asyncio.create_subprocess_exec(
            tool, "api", "--hostname", host, "--method", "GET", endpoint,
            cwd="/", env=env, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        raise ValueError(f"Cannot run {tool}. Check the tmux server PATH.") from None
    tail = bytearray()
    truncated = False
    try:
        while True:
            block = await proc.stdout.read(16384)
            if not block:
                break
            tail.extend(block)
            if document:
                if len(tail) > 2 * 1024 * 1024:
                    raise ValueError("Review response too large. Open the review in your browser.")
                continue
            if len(tail) > MAX_BYTES:
                truncated = True
                del tail[:-MAX_BYTES]
        if await proc.wait():
            if document:
                raise ValueError("Review unavailable. Check access and provider authentication.")
            raise ValueError("Log unavailable. Check access, job completion and log retention.")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.communicate()
    return tail if document else sanitize(tail, truncated)


class JobStore:
    """Only numeric IDs observed from trusted provider calls are selectable."""
    def __init__(self):
        self.records = OrderedDict()
        self.slots = asyncio.Semaphore(2)

    def remember(self, item, source):
        if not source:
            return
        self.records[item["id"]] = source
        if len(self.records) > 200:
            self.records.popitem(last=False)

    def source(self, item):
        record = self.records.get(item["id"])
        if not record:
            raise ValueError("No job snapshot for this alert. Run hr forge --ci for current checks.")
        return record

    async def inspect(self, item, job_id=None):
        record = self.source(item)
        provider, host, project, jobs = record.provider, record.host, record.project, record.jobs
        if job_id is None:
            return {"version": 1, "jobs": jobs}
        if type(job_id) is not int or job_id <= 0 or not any(j.get("id") == job_id for j in jobs):
            raise ValueError("Unknown job for this alert.")
        if provider == "github":
            tool, path = "gh", f"repos/{project}/actions/jobs/{job_id}/logs"
        else:
            tool, path = "glab", f"projects/{quote(project, safe='')}/jobs/{job_id}/trace"
        async def fetch():
            async with self.slots:
                return await download(tool, host, path)

        try:
            lines = await asyncio.wait_for(fetch(), 15)
        except asyncio.TimeoutError:
            raise ValueError("Log request timed out.") from None
        return {"version": 1, "lines": lines}
