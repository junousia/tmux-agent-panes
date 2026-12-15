#!/usr/bin/env bash
set -eu
dir=$(cd "$(dirname "$0")" && pwd)
printf -v launcher '%q' "$dir/bin/tmux-agent-panes"
rename_format=$(tmux show-options -gqv automatic-rename-format)
if [[ $rename_format != *'#{@agent-panes-program}'* ]]; then
  tmux set-option -g automatic-rename-format \
    "#{?#{&&:#{@agent-panes-terminal},#{@agent-panes-program}},#{@agent-panes-program},$rename_format}"
fi
tmux set-option -g @agent-panes-launcher "$dir/bin/tmux-agent-panes"
"$dir/bin/tmux-agent-panes" bind-overlay-clicks
tmux run-shell -b "$launcher watch"
