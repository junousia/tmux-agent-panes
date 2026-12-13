"""Normalize review decisions without storing identities or comment text."""
import asyncio
import json


def github_review(pr):
    decision = {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested",
                "REVIEW_REQUIRED": "review required"}.get(pr.get("reviewDecision"))
    latest = pr.get("latestReviews")
    count = None
    if isinstance(latest, list):
        count = sum(r.get("state") == "APPROVED" for r in latest)
        if not decision:
            if any(r.get("state") == "CHANGES_REQUESTED" for r in latest):
                decision = "changes requested"
            elif count:
                decision = "approval received"
            else:
                decision = "pending"
    return {"decision": decision, "approvals": count}


async def gitlab_review(run, api, path, mr):
    decision = {"requested_changes": "changes requested", "not_approved": "review required"}.get(
        mr.get("detailed_merge_status"))
    count = None
    try:
        data = json.loads(await run(*api, path + "/approvals"))
        count = len(data["approved_by"])
        # GitLab can mark a zero-requirement MR approved without a human review.
        if not decision:
            if count and data.get("approved"):
                decision = "approved"
            else:
                decision = "approval received" if count else "pending"
    except (ValueError, KeyError, TypeError, asyncio.TimeoutError):
        pass  # An inaccessible approval endpoint must not hide pipeline results.
    return {"decision": decision, "approvals": count}
