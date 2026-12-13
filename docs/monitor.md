# Floating Agents monitor

On tmux 3.8, **prefix + W** toggles the monitor in the current window.
The panel leaves keyboard focus in your pane. With tmux mouse mode enabled,
click an agent row to focus or attach the agent. **Prefix + Alt-b** returns
to your previous pane.

![Expanded monitor showing custom agent names and states](screenshots/agents-monitor-expanded.png)

## Layout

The default monitor lists waiting and working agents. Set the following
options in your tmux configuration and reload the plugin.

| Option | Values | Default |
| --- | --- | --- |
| `@agent-panes-monitor-mode` | `standard` lists waiting and working agents. `compact` shows counts only. `expanded` includes all live agents. `attention` lists waiting agents. | `standard` |
| `@agent-panes-monitor-position` | `top-left`, `top-right`, `bottom-left` or `bottom-right` | `bottom-right` |
| `@agent-panes-monitor-width` | Maximum width including the border, at least 20 columns. | 40 columns |
| `@agent-panes-monitor-height` | Maximum height including the border, at least three rows. | Eight rows, or 12 in expanded mode |
| `@agent-panes-monitor-auto` | `on` or `off` | `off` |

The panel shrinks to fit its contents and the available window size. Invalid
values use the defaults. The palette and status colors follow the existing
monitor options.

```tmux
set -g @agent-panes-monitor-mode expanded
set -g @agent-panes-monitor-position top-right
set -g @agent-panes-monitor-width 48
set -g @agent-panes-monitor-height 10
```

## Automatic attention

Set `@agent-panes-monitor-auto on` to show a waiting-only monitor in each
attached client's current window while any agent is blocked. Automatic
monitors close when no agent is blocked or the last client leaves the window.
A manually opened monitor stays visible in that window and uses its configured
mode. When a monitor is visible, **prefix + W** closes it and suppresses
automatic reopening in that window until all waiting agents have resumed or
exited. Press **prefix + W** again to open a monitor immediately.

The automatic monitor follows live waiting state, like the status count
and **prefix + Alt-a**. Inbox snoozes, acknowledgments, and toast policies
leave that state intact. Temporary per-window suppression resets on
bridge restart.
