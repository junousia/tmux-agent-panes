import json
from pathlib import Path
import unittest

import test_attention
from agent_panes.api.registry import METHODS, OPT_IN, READ
from agent_panes.cli.routes import RESERVED, route


class ContractTest(unittest.TestCase):
    def test_existing_methods(self):
        methods = json.loads((Path(__file__).parent / "fixtures/api-v1.json").read_text())
        for method, fields in methods.items():
            required, optional = METHODS[method]
            self.assertEqual(list(required), fields["required"], method)
            self.assertLessEqual(set(fields["optional"]), set(optional), method)

    def test_mcp_permissions(self):
        self.assertEqual(READ, set("capabilities list get read task.list task.history schedule.list workflow.get workflow.list".split()))
        self.assertFalse(READ & OPT_IN)
        self.assertLessEqual(READ | OPT_IN, METHODS.keys())
        for name in READ | OPT_IN:
            self.assertFalse(name.startswith(("trigger.", "wake.", "mission.accept", "ops", "health")))

    def test_literal_launch(self):
        for command in RESERVED - {"operator"}:
            self.assertEqual(route(["--", command]), ["run", command])
            self.assertNotEqual(route([command])[0], "run-alias")
        self.assertEqual(route(["my-agent", "--help"]), ["run-alias", "my-agent", "--help"])
