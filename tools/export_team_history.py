"""One-time operator export of retired records from the current Core route."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from agent_panes.storage.task_store import ledger_path


def export(destination):
    if os.environ.get("HC_TERMINAL_ID"):
        raise ValueError("Run the export from an operator shell outside Core.")
    path = ledger_path(mailbox=True)
    if not path.is_file():
        raise ValueError("No mailbox ledger for this Core route.")
    # Read historical schemas directly. Never migrate a ledger during export.
    db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
    try:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        queries = {
            "missions": "SELECT id, team, root, owner, data FROM missions ORDER BY rowid",
            "artifacts": ("SELECT team, root, name, revision, kind, author, created_ms, checkout, sha256, text "
                          "FROM artifacts ORDER BY team, root, name, revision"),
        }
        counts = {}
        # Exclusive creation prevents overwriting an existing file or following a symlink.
        with open(destination, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            try:
                for table, query in queries.items():
                    counts[table] = 0
                    if table not in tables:
                        continue
                    for row in db.execute(query):
                        record = dict(row)
                        if table == "missions":
                            record["data"] = json.loads(record["data"])
                        output.write((json.dumps({"table": table, "record": record}) + "\n").encode())
                        counts[table] += 1
                output.flush()
            except BaseException:
                destination.unlink()
                raise
        return counts
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New private JSON Lines file")
    try:
        print(json.dumps(export(parser.parse_args().destination)))
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.error(str(exc))
