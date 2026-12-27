"""One explicitly pinned, pull-only operator mailbox route."""
from agent_panes.communication import conversations, mailbox
from agent_panes.storage.task_store import ledger


def check(db, entry):
    current = mailbox.identity(db, entry["alias"])
    mailbox.permit(all(current[k] == entry[k] for k in ("address", "created_ms", "team", "role")),
                   "Mailbox binding changed.")


async def deliver(entry, text, execute):
    mailbox.validate(dict(text=text))
    live = await execute("get", {"address": entry["address"]})
    mailbox.permit(live["state"] == "live" and live["address"] == entry["address"]
                   and live["created_ms"] == entry["created_ms"])
    with ledger(mailbox=True) as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        check(db, entry)
        receipt = mailbox.deliver(db, mailbox.OPERATOR, entry["alias"], text, "request",
                                  payload=conversations.encode({"source": "a2a"}), wake=False)
        return receipt["message_id"]


def status(entry, mid):
    with ledger(mailbox=True, readonly=True) as store, store.db as db:
        db.execute("BEGIN")
        check(db, entry)
        return mailbox.operate(db, mailbox.OPERATOR, "status", {"message_id": mid})
