"""One private preview per live popup. Only automatic reloads may reuse it."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def preview_key(terminal):
    # Exclude formatted waiting ages and other terminals' revisions.
    fields = ("address", "cwd", "name", "display_name", "agent", "labels", "status", "status_ms",
              "title", "attached", "created_ms", "turn_announced", "preview_epoch")
    data = [terminal.get(key) for key in fields]
    return hashlib.blake2s(json.dumps(data, sort_keys=True).encode(), digest_size=16).hexdigest()


def configure_preview(cmd, env, directory):
    env["AGENT_PANES_PREVIEW"] = str(Path(directory) / "preview")
    # Read the key and body through one descriptor, even if another preview
    # atomically replaces the file. The hidden third field contains only hex.
    cmd.append("""--preview=cache="$AGENT_PANES_PREVIEW"
if [ "$FZF_ACTION" = async ] && [ -f "$cache" ]; then
    ( IFS= read -r key && [ "$key" = {3} ] && exec cat ) < "$cache" && exit 0
fi
exec "$AGENT_PANES_BIN" preview-agent {1} "$AGENT_PANES_CLIENT" {3}""")
    cmd.append('--bind=ctrl-r:execute-silent(rm -f "$AGENT_PANES_PREVIEW")+refresh-preview')


def save_preview(key, content):
    path = os.environ.get("AGENT_PANES_PREVIEW")
    if not key or not path:
        return
    pending = None
    try:
        # Keep terminal content confined to the popup's private directory.
        with tempfile.NamedTemporaryFile(dir=Path(path).parent, delete=False) as stream:
            pending = Path(stream.name)
            stream.write((key + "\n" + content).encode())
        pending.replace(path)
    except OSError:
        # A cache miss or a closing popup must never suppress the preview.
        if pending:
            try:
                pending.unlink()
            except OSError:
                pass
