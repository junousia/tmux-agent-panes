"""Resolve Core identity before opening the mailbox transaction."""
from contextlib import nullcontext
import os
import sqlite3

from agent_panes.communication import conversations
from agent_panes.communication.mailbox import EXPECTED, OPERATOR, actor, bind, identity, operate, permit, validate
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger


def card_mail(binding, message_id=None):
    """Private operator view. Verify the card and read mail in one snapshot."""
    permit(not os.environ.get("HC_TERMINAL_ID") and EXPECTED.get() is None,
           "Open conversations from an operator shell.")
    alias, address, created_ms = binding
    try:
        with ledger(mailbox=True, readonly=True) as store, store.db as db:
            db.execute("BEGIN")
            row = identity(db, alias)
            permit(address and created_ms is not None and
                   (row["address"], row["created_ms"]) == (address, created_ms),
                   "Mailbox changed. Return to the card and reload.")
            if message_id is None:
                return conversations.participating(db, alias, 100)
            conversations.lookup(db, alias, message_id)
            return operate(db, OPERATOR, "inspect", dict(message_id=message_id))
    except sqlite3.Error as error:
        raise Failure("unavailable", "Mailbox storage unavailable.") from error


async def dispatch(action, p, execute):
    validate(p)
    caller = os.environ.get("HC_TERMINAL_ID")
    if action in ("bind", "unbind"):
        permit(not caller, "Bind mailboxes from an operator shell outside Core.")
    address = p.get("address") or caller
    terminal = None
    if address:
        try:
            terminal = await execute("get", dict(address=address))
        except Failure as error:
            if caller and address == caller and error.kind == "core_error":
                raise Failure(error.kind, f"{error} Check HC_TERMINAL_ID and the Core session. "
                              "Ask the operator to verify the mailbox binding.") from error
            raise
        if terminal["state"] != "live" or terminal["address"] != address:
            raise Failure("stale_target", "Expected a live local terminal.")
    readonly = action in {"list", "whoami", "sent", "inbox", "thread", "status", "overview", "inspect"}
    try:
        with ledger(mailbox=True, readonly=readonly) as store:
            db = store.db
            with (store.lock("wake") if action in ("bind", "unbind", "team") else nullcontext()), db:
                db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
                me = OPERATOR if action in ("bind", "unbind") else actor(db, terminal)
                if EXPECTED.get() is not None:
                    expected = EXPECTED.get()
                    identity(db, expected)
                    permit(expected == me, "MCP mailbox does not match the caller.")
                if action in ("bind", "unbind"):
                    return bind(db, action, p, terminal)
                return operate(db, me, action, p)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Mailbox storage unavailable.") from error
