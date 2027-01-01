import json
from pathlib import Path
import unittest

from agent_panes.api.registry import METHODS, OPT_IN, READ
from agent_panes.cli.routes import RESERVED, route


class ContractTest(unittest.TestCase):
    def test_existing_methods(self):
        methods = json.loads((Path(__file__).parents[1] / "fixtures/api-v1.json").read_text())
        retired = {m for m in methods if m.startswith(("mission.", "artifact."))}
        self.assertEqual(set(methods) - METHODS.keys(), retired)
        self.assertFalse(any(m.startswith(("mission.", "artifact.")) for m in METHODS.keys() | OPT_IN))
        for method in methods.keys() - retired:
            fields = methods[method]
            required, optional = METHODS[method]
            self.assertEqual(list(required), fields["required"], method)
            self.assertLessEqual(set(fields["optional"]), set(optional), method)

    def test_mcp_permissions(self):
        self.assertEqual(READ, set("capabilities list get read task.list task.history schedule.list workflow.get workflow.list".split()))
        self.assertFalse(READ & OPT_IN)
        self.assertLessEqual(READ | OPT_IN, METHODS.keys())
        for name in READ | OPT_IN:
            self.assertFalse(name.startswith(("trigger.", "wake.", "mission.accept", "ops", "health")))

    def test_system_aliases_share_canonical_commands(self):
        from agent_panes.cli.headless_cli import parse, parser
        for args in (["health", "--verify"], ["ops"], ["capabilities", "--json"]):
            self.assertEqual(parse(["agent", *args]), parse(args))
            self.assertNotIn(args[0], parser().format_help())
        self.assertEqual(parse(["health", "--verify"]), ("health", {"verify": True}))

    def test_literal_launch(self):
        for command in RESERVED - {"operator"}:
            self.assertEqual(route(["--", command]), ["run", command])
            self.assertNotEqual(route([command])[0], "run-alias")
        self.assertEqual(route(["my-agent", "--help"]), ["run-alias", "my-agent", "--help"])

    def test_wake_call_budget(self):
        import asyncio
        from benchmark_wake import sample
        for count in (0, 1, 10, 50):
            with self.subTest(count=count):
                result = asyncio.run(sample(count, repeats=3))
                self.assertEqual(result["calls_per_tick"], int(count > 0))
