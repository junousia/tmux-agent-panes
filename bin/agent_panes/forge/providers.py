"""Provider-specific GET requests and normalized, same-project review results."""
import json
from urllib.parse import quote, urlencode

from agent_panes.shared.formatting import clean


def github(key):
    owner = key.project.split("/")[0]
    query = urlencode(dict(state="open", head=owner + ":" + key.branch, per_page=100))
    return "gh", f"repos/{key.project}/pulls?{query}"


def gitlab(key):
    query = urlencode(dict(state="opened", source_branch=key.branch, per_page=100))
    return "glab", f"projects/{quote(key.project, safe='')}/merge_requests?{query}"


def github_match(key, row):
    head = row.get("head") or {}
    project = (head.get("repo") or {}).get("full_name") or ""
    if head.get("ref") == key.branch and project.casefold() == key.project.casefold():
        return row["number"], row["base"]["ref"], row["html_url"]


def gitlab_match(key, row):
    if (row.get("source_branch") == key.branch and row.get("source_project_id")
            and row["source_project_id"] == row.get("target_project_id")):
        return row["iid"], row["target_branch"], row["web_url"]


PROVIDERS = {"github": (github, github_match), "gitlab": (gitlab, gitlab_match)}


def normalize(key, rows):
    if not isinstance(rows, list):
        raise ValueError("Unexpected review response.")
    _, match = PROVIDERS[key.provider]
    matches = []
    for row in rows:
        result = match(key, row)
        if result is None:
            continue
        number, target, link = result
        if not isinstance(number, int) or not link.startswith("https://" + key.host + "/"):
            raise ValueError("Invalid review metadata.")
        matches.append(dict(number=number, title=clean(row["title"]), url=clean(link),
                            target=clean(target), draft=bool(row.get("draft"))))
    return matches


async def reviews(run, key):
    endpoint_for, _ = PROVIDERS[key.provider]
    tool, endpoint = endpoint_for(key)
    data = await run(tool, "api", "--hostname", key.host, "--method", "GET", endpoint)
    if data is None:
        auth = await run(tool, "auth", "status", "--hostname", key.host)
        if auth is None:
            raise ValueError(f"Check {tool} authentication. Run {tool} auth login --hostname {key.host}.")
        raise ValueError(f"{tool} lookup failed. Check project access, connectivity and rate limits.")
    try:
        return normalize(key, json.loads(data))
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(f"Unexpected {tool} review response.") from None
