from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from agent_panes.shared.errors import Failure
from agent_panes.storage.migrations import STEPS, migrate, revision


class MigrationTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.fixture("23")

    def fixture(self, version):
        self.db.executescript((Path(__file__).parents[1] / f"fixtures/v0.{version}.sql").read_text())

    def test_interrupted_task_preserves_reservation(self):
        self.db.execute("INSERT INTO tasks VALUES ('a','[]','/tmp',1)")
        self.db.execute("INSERT INTO runs VALUES ('b','a','key','uncertain',1,2,NULL,NULL,NULL,'lost')")
        self.db.commit()
        for _ in range(2):
            migrate(self.db, mailbox=False)
        self.assertEqual(self.db.execute("SELECT key,state,error FROM runs").fetchone(),
                         ("key", "uncertain", "lost"))
        self.assertEqual(revision(self.db, "automation"), 1)
        with self.assertRaises(Failure):
            migrate(self.db, mailbox=True)

    def test_mail_history(self):
        self.fixture("29")
        self.db.execute("INSERT INTO identities VALUES ('worker','t1',99)")
        self.db.execute("INSERT INTO messages(message_id,text) VALUES ('m1','history')")
        self.db.commit()
        migrate(self.db, mailbox=True)
        self.assertEqual(self.db.execute("SELECT text FROM messages").fetchone(), ("history",))
        self.assertEqual(self.db.execute("SELECT address,created_ms FROM identities WHERE name='worker'").fetchone(),
                         ("t1", 99))
        self.assertEqual(self.db.execute("SELECT count(*) FROM wakes").fetchone(), (0,))

    def test_rollback_and_retry(self):
        with patch.dict(STEPS, automation=STEPS["automation"] + (("INVALID SQL",),)):
            with self.assertRaises(sqlite3.Error):
                migrate(self.db, mailbox=False)
        self.assertEqual(revision(self.db, "automation"), 0)
        self.assertFalse(self.db.execute("SELECT 1 FROM sqlite_master WHERE name='guards'").fetchone())
        migrate(self.db, mailbox=False)
        self.db.execute("PRAGMA user_version=2")
        with self.assertRaises(Failure):
            migrate(self.db, mailbox=False)

    def test_watcher_upgrade(self):
        self.fixture("29")
        with patch.dict(STEPS, mail=STEPS["mail"][:1]):
            migrate(self.db, mailbox=True)
        self.assertEqual(revision(self.db, "mail"), 1)
        with patch.dict(STEPS, mail=STEPS["mail"] + (("INVALID SQL",),)):
            with self.assertRaises(sqlite3.Error):
                migrate(self.db, mailbox=True)
        self.assertEqual(revision(self.db, "mail"), 1)
        migrate(self.db, mailbox=True)
        self.assertEqual(self.db.execute("SELECT count(*) FROM watcher_jobs").fetchone(), (0,))
        with patch.dict(STEPS, mail=STEPS["mail"][:1]), self.assertRaises(Failure):
            migrate(self.db, mailbox=True)

    def test_result_wake_upgrade_and_rollback(self):
        self.fixture("29")
        with patch.dict(STEPS, mail=STEPS["mail"][:2]):
            migrate(self.db, mailbox=True)
        with self.db:
            self.db.execute("INSERT INTO wake_routes VALUES ('lead','approval',NULL,NULL,3)")
        with patch.dict(STEPS, mail=STEPS["mail"] + (("INVALID SQL",),)):
            with self.assertRaises(sqlite3.Error):
                migrate(self.db, mailbox=True)
        self.assertEqual(revision(self.db, "mail"), 2)
        self.assertEqual(len(self.db.execute("SELECT * FROM wake_routes").fetchone()), 5)
        migrate(self.db, mailbox=True)
        self.assertEqual(self.db.execute("SELECT name,daily,allow_results FROM wake_routes").fetchone(),
                         ("lead", 3, 0))
        self.assertEqual(revision(self.db, "mail"), 3)
        with patch.dict(STEPS, mail=STEPS["mail"][:2]), self.assertRaises(Failure):
            migrate(self.db, mailbox=True)
