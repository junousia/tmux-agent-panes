# tmux-agent-panes

Run Claude, Codex, Kiro or another coding agent in your current tmux pane.
Leave it working, jump to an agent that needs input and return to your
previous split. [Herdr Core](https://github.com/herdrdev/herdr-core) keeps
the terminals alive across attachments.

![Agents grouped by status with a live terminal preview](docs/screenshots/dashboard.png)

## Install

Requires tmux 3.6+, [Herdr Core](https://github.com/herdrdev/herdr-core#install)
(`hc`), Python 3 and Bash on PATH. Tested with Herdr Core 0.1.20, 0.1.21 and 0.1.23.

With [TPM](https://github.com/tmux-plugins/tpm), add this to your tmux configuration
and press `prefix + I`. Add `~/.tmux/plugins/tmux-agent-panes/bin` to your shell
PATH when using TPM's default plugin directory.

```tmux
set -g @plugin 'junousia/tmux-agent-panes'
```

For a manual install, clone the release and add its `bin` directory to your
shell PATH.

```sh
git clone --branch v0.55.0 https://github.com/junousia/tmux-agent-panes.git ~/.local/share/tmux-agent-panes
```

Add the following line to your tmux configuration and reload it.

```tmux
run-shell '~/.local/share/tmux-agent-panes/tmux-agent-panes.tmux'
```

## Quick start

`prefix` means your configured tmux prefix, which defaults to Ctrl-B.

1. Run `hr codex`, `hr claude` or `hr kiro` in your checkout.
2. Press **Ctrl-Backslash** to return to the shell while the agent keeps running.
3. Press **prefix + A** and **Enter** to return to the agent.
4. Use **prefix + Alt-a** to answer a waiting agent and **prefix + Alt-b** to go back.

Run `hr setup` to change shortcuts, notifications, appearance and profiles.
Use `hr doctor` inside tmux to check the installation, bridge and optional
runners. After an upgrade, reload your tmux configuration. If the running
build still differs, run `tmux-agent-panes restart` inside tmux.

## Controls

| After prefix | What happens |
| --- | --- |
| **A** | Browse agents across tmux sessions with a terminal preview |
| **Alt-a** | Jump to an agent waiting for input |
| **Alt-b** | Return to your previous pane |
| **Alt-i** | Review notifications and history |
| **W** | Toggle the floating monitor on tmux 3.8+ |

In **Agents**, type to search. **Enter** opens the selected agent and
**Ctrl-S** opens another view in a split. Press **Ctrl-O** to find actions
or **Ctrl-B** for settings. [All shortcuts and overrides](docs/interactive.md#controls)

![Actions for the selected agent and the tmux server](docs/screenshots/agent-actions.png)

## Choose a workflow

| Goal | Start here |
| --- | --- |
| Send a prompt to idle agents in a checkout | [Ctrl-T · Delegate](docs/interactive.md#delegate-a-task) |
| Track a request through to a reply | [Ctrl-F · Conversations](docs/messaging.md) |
| Find a teammate and connect a mailbox | [Ctrl-K · Agent card](docs/profiles.md#agent-cards) |
| Review GitHub or GitLab checks | [Ctrl-G · Repository](docs/interactive.md#git--ci-in-agents) |
| Run scheduled checks and send new alerts to agents | [Ctrl-E · Automation](docs/watchers.md) |
| Inspect deliveries, schedules and runner state | [Ctrl-P · Health](docs/teams.md#operations) |

[tmux-git-workspaces](https://github.com/junousia/tmux-git-workspaces)
is an optional companion that groups windows by repository. Its
[Workspaces picker](docs/interactive.md#workspaces-integration) opens
Agents scoped to a checkout and lets you launch an agent there.

## Upgrading from v0.54

[Review the migration guide](docs/teams.md#upgrade-guide) before updating
mission, artifact or HTTP clients. Reload the plugin to replace the bridge.

## Documentation

- [Interactive guide](docs/interactive.md) · [Notifications](docs/interactive.md#notifications-and-status) · [Monitor](docs/monitor.md)
- [Setup and environment](docs/profiles.md) · [Troubleshooting](docs/troubleshooting.md)
- [Headless CLI and API](docs/headless.md) · [Automation](docs/automation.md) · [Team health](docs/teams.md)
- [Project wiki](docs/wiki/index.md) · [Upstream status](docs/wiki/upstream-status.md) · [Roadmap](docs/wiki/roadmap.md)

Run `hr --llms` for the [offline topic index](llms.txt), `hr --llms interactive`
for shortcuts or `hr --llms all` for the [full agent reference](bin/llms-all.txt).
Use `hr capabilities` to check the installed API.

## Development

See the [extension checklist](docs/development.md), [architecture guide](docs/architecture.md) and [repository instructions](AGENTS.md).
Run `python3 -B -m unittest discover -s tests` for the isolated suite.

[MIT license](LICENSE)
