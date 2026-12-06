# tmux-agent-panes

Run a coding agent interactively in the current tmux pane. Herdr Core owns
the terminal so you can leave the pane and reattach later. The plugin browses
local Core terminals across all sessions on the current tmux server.

## Install

Requires tmux 3.6+, [Herdr Core](https://github.com/herdrdev/herdr-core#install)
(`hc`), Python 3, Bash, and fzf on PATH. Tested with Herdr Core 0.1.21.

```sh
git clone --branch v0.1.0 https://github.com/junousia/tmux-agent-panes.git ~/.local/share/tmux-agent-panes
```

Add `~/.local/share/tmux-agent-panes/bin` to your shell PATH. Add the following
line to your tmux configuration and reload that configuration.

```tmux
run-shell '~/.local/share/tmux-agent-panes/tmux-agent-panes.tmux'
```

## Launch an agent

From a tmux pane in the desired checkout, run `hr codex` or `hr claude`.
Arguments go to the program. The launcher adds
`--no-daemon` for Codex. Ctrl-\\ detaches and returns to your shell.
To make a plain interactive `codex` launch use Core, this optional Bash/Zsh
function forwards other invocations to the installed CLI:

    codex() {
      if [ "$#" -eq 0 ] && [ -n "$TMUX" ] && [ -t 0 ] && [ -t 1 ]; then
        tmux-agent-panes run codex
      else
        command codex "$@"
      fi
    }

Windows with automatic naming show the attached program's name. After detach,
tmux resumes its usual naming for the active pane.

## Controls

| Key after prefix | Action | Override |
| --- | --- | --- |
| A | Browse terminals with a screen preview. Enter focuses the attached pane or opens a new attachment. | @agent-panes-agents-key |
| Alt-a | Jump to the only blocked terminal or pick among several. | @agent-panes-attention-key |
| Alt-b | Return to the pane you jumped from. | @agent-panes-back-key |

Set binding options before loading the plugin. Use `off` to skip a binding.
Only attachments made through this plugin register their pane. The original
launch directory identifies the checkout in the picker. Each opening reads the
latest Core status. Programs without a status report display as live.

Tmux shows a four-second message when a local agent needs input, completes a
turn, or exits. These messages use the Core event stream and leave the current
pane selected. Use `prefix + Alt-a` to jump to an agent that needs input.
Set `set -g @agent-panes-toasts off` in tmux to mute the messages. Set it to `on`
and reload the plugin to resume.

For an optional count in your current status bar, include
`#(/path/to/tmux-agent-panes/bin/tmux-agent-panes status)` in your tmux status format.
The count updates on tmux status redraw and stays empty when no terminal reports
blocked. This version reads agent state from Core and works independently of
tmux-workspaces.

## License

[MIT](LICENSE)
