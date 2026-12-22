"""Parse the send guard in a live or tagged OpenRPC schema."""
import re


def send_contract(schema):
    def values(node, depth=0):
        if depth > 12:
            raise ValueError("Recursive schema")
        if "$ref" in node:
            if not node["$ref"].startswith("#/"):
                raise ValueError("External schema reference")
            target = schema
            for key in node["$ref"][2:].split("/"):
                target = target[key]
            return values(target, depth + 1)
        if node.get("type") == "null":
            return []
        for field in ("anyOf", "oneOf"):
            if field in node:
                return [v for part in node[field] for v in values(part, depth + 1)]
        return [node["const"]] if "const" in node else node["enum"]

    params = next((m["params"] for m in schema["methods"] if m["name"] == "terminal.send"), [])
    names = [p["name"] for p in params]
    guard = next((p["schema"] for p in params if p["name"] == "if"), None)
    if not guard:
        raise ValueError("Missing terminal.send guard")
    states = values(guard)
    if not states or not all(isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", s) for s in states + names):
        raise ValueError("Unexpected terminal.send contract")
    return sorted(set(states)), sorted(set(names))
