"""Static dependency checks include local imports and registered lazy handlers."""
import ast
from graphlib import TopologicalSorter
from importlib import import_module
from importlib.util import resolve_name
from pathlib import Path
import sys
import unittest

BIN = Path(__file__).resolve().parents[2] / "bin"
sys.path.insert(0, str(BIN))
from agent_panes.api.registry import HANDLERS, METHODS


def dependencies(name, path, modules):
    package = name if path.stem == "__init__" else name.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                child = base + "." + alias.name
                yield child if child in modules else base
        elif isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name


class ArchitectureTest(unittest.TestCase):
    def test_import_boundaries(self):
        modules = {}
        for path in (BIN / "agent_panes").rglob("*.py"):
            parts = path.relative_to(BIN).with_suffix("").parts
            modules[".".join(parts[:-1] if path.stem == "__init__" else parts)] = path
        graph = {}
        for name, path in modules.items():
            graph[name] = {d for d in dependencies(name, path, modules)
                           if d == "agent_panes" or d.startswith("agent_panes.")}
        graph["agent_panes.api.registry"].update("agent_panes." + h for h in HANDLERS.values())
        for name, deps in graph.items():
            self.assertFalse(deps - modules.keys(), (name, deps - modules.keys()))
            for package in ("shared", "storage", "integrations", "ui.components"):
                if name == "agent_panes." + package or name.startswith("agent_panes." + package + "."):
                    for dep in deps:
                        self.assertTrue(dep == "agent_panes" or dep.startswith(
                            ("agent_panes.shared.", "agent_panes." + package + ".")), (name, dep))
        tuple(TopologicalSorter(graph).static_order())

    def test_lazy_handlers(self):
        domains = {m.split(".")[0] for m in METHODS if "." in m}
        self.assertEqual(domains, HANDLERS.keys() | {"guard"})
        for handler in set(HANDLERS.values()):
            self.assertTrue(callable(import_module("agent_panes." + handler).dispatch))
