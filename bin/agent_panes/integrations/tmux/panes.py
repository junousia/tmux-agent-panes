"""tmux pane identities and the shared agent-view selection policy."""
from dataclasses import dataclass
from typing import NamedTuple

from agent_panes.shared.process import output


ADDRESS = "#{?@agent-panes-terminal,#{@agent-panes-terminal},#{@herdr-terminal}}"
OPENING = "@agent-panes-opening"
TARGET = "#{session_id}:#{window_id}.#{pane_id}"
PANE_FIELDS = ("#{session_id} #{window_id} #{pane_id} #{window_zoomed_flag} "
               "#{pane_active} #{pane_dead} " + ADDRESS + " #{" + OPENING + "}")
CLIENT_FIELDS = "#{client_pid} #{session_id} #{window_id} #{pane_id} #{client_name}"


class PaneTarget(NamedTuple):
    session: str
    window: str
    pane: str

    @property
    def target(self):
        return f"{self.session}:{self.window}.{self.pane}"


@dataclass(frozen=True)
class PaneView:
    location: PaneTarget
    zoomed: bool
    active: bool
    dead: bool
    address: str
    opening: str

    @classmethod
    def from_tmux(cls, line):
        session, window, pane, zoomed, active, dead, address, opening = line.split(" ", 7)
        return cls(PaneTarget(session, window, pane), zoomed == "1", active == "1", dead == "1",
                   address, opening.partition(":")[0])


def preferred_view(panes, address, origin=None, include_opening=False):
    candidates = (view for view in panes if not view.dead and
                  (view.address == address or (include_opening and view.opening == address)))

    def rank(view):
        return (origin is not None and view.location.session == origin.session,
                view.address == address,
                origin is not None and view.location == origin,
                origin is not None and view.location.window == origin.window,
                view.active)

    selected = max(candidates, key=rank, default=None)
    return selected.location if selected else None


def client_location(lines, name, pid=None):
    for line in lines:
        found_pid, session, window, pane, client = line.split(" ", 4)
        if client == name and session and window and pane:
            if pid is not None and found_pid != str(pid):
                raise ValueError("The originating tmux client changed")
            return PaneTarget(session, window, pane)
    raise ValueError("The originating tmux client was closed")


def local_origin(client):
    lines = output("tmux", "list-clients", "-F", CLIENT_FIELDS).splitlines()
    return client_location(lines, client)


def local_views():
    return [PaneView.from_tmux(line) for line in
            output("tmux", "list-panes", "-a", "-F", PANE_FIELDS).splitlines()]
