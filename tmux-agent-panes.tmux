#!/usr/bin/env bash
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
printf -v launcher '%q' "$dir/bin/tmux-agent-panes"
rename_format=$(tmux show-options -gqv automatic-rename-format)
if [[ $rename_format != *'#{@agent-panes-program}'* ]]; then
  tmux set-option -g automatic-rename-format \
    "#{?#{&&:#{@agent-panes-terminal},#{@agent-panes-program}},#{@agent-panes-program},$rename_format}"
fi
for pair in 'agents A' 'attention M-a' 'back M-b'; do
  read -r action default <<< "$pair"
  key=$(tmux show-options -gqv "@agent-panes-$action-key")
  [[ $key == off ]] && continue
  tmux bind-key "${key:-$default}" run-shell -b \
    "tmux display-popup -c #{q:client_name} -E -w 85% -h 70% $launcher $action #{q:client_name} #{client_pid} #{q:pane_id}"
done
if [[ $(tmux show-options -gqv @agent-panes-toasts) != off ]]; then
  tmux run-shell -b "$launcher watch"
fi
