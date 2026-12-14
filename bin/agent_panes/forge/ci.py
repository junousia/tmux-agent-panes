"""Read-only CI details. Provider responses never enter tmux snapshots directly."""
import asyncio
import json
from urllib.parse import quote

from agent_panes.shared.formatting import clean
from .logs import github_id
from .reviews import github_review, gitlab_review


def state(value):
    value = (value or "").lower()
    if value in ("failure", "failed", "error", "timed_out", "action_required", "startup_failure"):
        return "failed"
    if value in ("pending", "queued", "running", "in_progress", "waiting", "created",
                 "preparing", "scheduled", "requested", "waiting_for_resource"):
        return "running"
    if value in ("success", "passed"):
        return "passed"
    if value in ("cancelled", "canceled", "stale"):
        return "canceled"
    if value in ("manual", "blocked"):
        return "manual"
    if value in ("skipped", "neutral"):
        return "skipped"
    return "unknown"


def rollup(jobs):
    statuses = {job["state"] for job in jobs}
    return next((s for s in ("failed", "running", "canceled", "manual", "unknown", "passed", "skipped")
                 if s in statuses), "none")


def job(name, status, job_id=None):
    row = {"name": clean(name or "check")[:120], "state": state(status)}
    if type(job_id) is int and job_id > 0:
        row["id"] = job_id
    return row


async def github(run, key, number):
    data = await run("gh", "pr", "view", str(number), "--repo", f"{key.host}/{key.project}",
                     "--json", "headRefName,headRefOid,statusCheckRollup,state,reviewDecision,latestReviews")
    pr = json.loads(data)
    if pr["headRefName"] != key.branch or pr["state"] != "OPEN":
        raise ValueError("Review changed")
    jobs = [job(check.get("name") or check.get("context"),
                check.get("conclusion") or check.get("status") or check.get("state"), github_id(key, check))
            for check in pr["statusCheckRollup"] or []]
    return {"state": rollup(jobs), "jobs": jobs[:100], "revision": pr.get("headRefOid"),
            "review": github_review(pr)}


async def gitlab(run, key, number):
    api = ("glab", "api", "--hostname", key.host, "--method", "GET")
    project = "projects/" + quote(key.project, safe="")
    path = f"{project}/merge_requests/{number}"
    mr = json.loads(await run(*api, path))
    if mr["source_branch"] != key.branch or mr["state"] != "opened":
        raise ValueError("Review changed")
    review = await gitlab_review(run, api, path, mr)
    pipeline = mr.get("head_pipeline")
    if not pipeline:
        return {"state": "none", "jobs": [], "review": review}
    result = {"state": state(pipeline["status"]), "jobs": [], "review": review,
              "revision": str(pipeline["id"]), "sha": pipeline.get("sha")}
    path = f"{project}/pipelines/{int(pipeline['id'])}/jobs?per_page=100"
    data = await run(*api, path)
    if data is None:
        result["jobs_unavailable"] = True
    else:
        result["jobs"] = [job(row["name"], row["status"], row.get("id")) for row in json.loads(data)[:100]]
    return result


async def enrich(run, key, rows):
    fetch = {"github": github, "gitlab": gitlab}[key.provider]

    async def detail(row):
        try:
            ci = await fetch(run, key, row["number"])
        except (ValueError, KeyError, TypeError, AttributeError, asyncio.TimeoutError):
            ci = {"state": "unavailable", "jobs": []}
        return dict(row, review=ci.pop("review", {}), ci=ci)

    # Bound provider fan-out even for branches targeting many releases.
    return list(await asyncio.gather(*(detail(row) for row in rows[:3]))) + rows[3:]
