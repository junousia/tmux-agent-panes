#!/usr/bin/env bash
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
printf -v launcher '%q' "$dir/bin/tmux-agent-panes"
rename_format=$(tmux show-options -gqv automatic-rename-format)
if [[ $rename_format != *'#{@agent-panes-program}'* ]]; then
  tmux set-option -g automatic-rename-format \
    "#{?#{&&:#{@agent-panes-terminal},#{@agent-panes-program}},#{@agent-panes-program},$rename_format}"
fi
for pair in 'agents A' 'attention M-a' 'open-inbox M-i' 'back M-b' 'monitor W'; do
  read -r action default <<< "$pair"
  key=$(tmux show-options -gqv "@agent-panes-${action#open-}-key")
  [[ $key == off ]] && continue
  tmux bind-key "${key:-$default}" run-shell -b \
    "$launcher $action #{q:client_name} #{client_pid} #{q:pane_id}"
done
tmux set-option -g @agent-panes-launcher "$dir/bin/tmux-agent-panes"
"$dir/bin/tmux-agent-panes" bind-overlay-clicks
tmux run-shell -b "$launcher watch"
