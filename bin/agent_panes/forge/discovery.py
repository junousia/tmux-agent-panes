"""Resolve a checkout into a credential-free, branch-specific review key."""
from dataclasses import dataclass
import re
from urllib.parse import urlsplit


@dataclass(frozen=True)
class ReviewKey:
    provider: str
    host: str
    project: str
    branch: str


def identify(remote, branch, gitlab_host=None):
    if "://" not in remote:
        match = re.fullmatch(r"(?:[\w.-]+@)?([\w.-]+):(.+)", remote)
        if not match:
            raise ValueError("Expected an HTTPS or SSH Git remote.")
        remote = "ssh://" + match[1] + "/" + match[2]
    try:
        url = urlsplit(remote)
        host = url.hostname or ""
    except ValueError:
        raise ValueError("Invalid Git remote.") from None
    if url.scheme == "https" and ":" in url.netloc.rsplit("@", 1)[-1]:
        raise ValueError("HTTPS remotes with custom ports are unsupported.")
    if url.scheme not in ("https", "ssh") or url.query or url.fragment:
        raise ValueError("Expected an HTTPS or SSH Git remote.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", host):
        raise ValueError("Invalid Git remote hostname.")
    project = url.path.strip("/")
    if project.endswith(".git"):
        project = project[:-4]
    parts = project.split("/")
    if len(parts) < 2 or any(not re.fullmatch(r"[\w.-]+", part) or part in (".", "..") for part in parts):
        raise ValueError("Invalid repository path.")
    if gitlab_host and host != gitlab_host.lower():
        raise ValueError("The requested GitLab host does not match the remote.")
    if host == "github.com" and (gitlab_host or len(parts) != 2):
        raise ValueError("Expected a GitHub owner/repository remote without --gitlab-host.")
    if host == "github.com":
        provider = "github"
    elif host == "gitlab.com" or gitlab_host:
        provider = "gitlab"
    else:
        raise ValueError("Unsupported Git host. For self-managed GitLab use --gitlab-host HOST.")
    return ReviewKey(provider, host, project, branch)


async def discover(run, cwd, remote, gitlab_host):
    if not isinstance(remote, str) or not re.fullmatch(r"[\w][\w.-]*", remote):
        raise ValueError("Invalid Git remote name.")
    git = ("git", "-C", cwd)
    url = await run(*git, "remote", "get-url", remote)
    if not url:
        raise ValueError("No matching Git remote in this checkout. Check --remote.")
    # --short can return heads/topic when a tag has the same name.
    ref = await run(*git, "symbolic-ref", "--quiet", "HEAD")
    if not ref or not ref.startswith("refs/heads/"):
        raise ValueError("No current branch. Check whether HEAD is detached.")
    return identify(url, ref[len("refs/heads/"):], gitlab_host)
