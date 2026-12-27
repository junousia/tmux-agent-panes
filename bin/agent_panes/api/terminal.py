"""Shared Core snapshots, local send exclusion and write uncertainty."""
import asyncio
import fcntl
import os
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from agent_panes.shared.errors import Failure
from agent_panes.integrations.herdr.core import agent_name, eligible
from agent_panes.shared.formatting import clean
from agent_panes.integrations.herdr.rpc import CoreRPC, CoreRejected


def summary(term):
    status = term.get("status") or {}
    fg = term.get("foreground") or {}
    return dict(pid=term.get("pid"), foreground_pid=fg.get("pid"), foreground_name=fg.get("name"),
                address=term["address"], created_ms=term["created_ms"], name=clean(agent_name(term)),
                cwd=term["cwd"], state=term["state"], status=status.get("state"),
                activity=clean(status.get("msg") or status.get("title") or term.get("title") or ""),
                app=status.get("app"), turn=term.get("turn"), exit_code=term.get("exit_code"),
                can_send=bool(eligible(term)))


@contextmanager
def send_lock(address):
    # Advisory exclusion across headless clients using the same runtime directory.
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".cache")
    path = base / "tmux-agent-panes"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / (address + ".lock")).open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure("busy", "Another headless send is pending for this address.") from None
        yield


@asynccontextmanager
async def session():
    rpc = CoreRPC()
    submitted = False

    def writing():
        nonlocal submitted
        submitted = True

    try:
        yield rpc, writing
    except CoreRejected as error:
        raise Failure("core_error", clean(str(error))) from error
    except (OSError, ValueError, TypeError, KeyError, AttributeError, asyncio.TimeoutError) as error:
        if submitted:
            raise Failure("unconfirmed", "Check Core before retrying. The operation may have succeeded.") from error
        raise Failure("unavailable", "Cannot reach Core or decode its response. Check hc and its session.") from error
    finally:
        await rpc.close()
