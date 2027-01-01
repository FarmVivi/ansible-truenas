"""Static contract: no module may write to the middleware in check mode.

Every middleware call whose method is not a known read must sit under a test of
``module.check_mode``, or in a local function whose callers all do.
"""

import ast
import pathlib

import pytest

MODULES = sorted((pathlib.Path(__file__).parents[2] / "plugins" / "modules").glob("*.py"))
READS = {
    "query", "config", "get_instance", "info", "version", "status", "state", "boot_id", "host_id", "product_name",
    "product_type", "build_time", "environment", "feature_enabled", "getacl", "stat", "listdir", "get_next_uid",
    "device_to_identifier", "official_repositories", "available", "get_activated_pool", "get_iocroot",
}


def parents(tree):
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def guarded(node, up):
    """True if an enclosing ``if`` tests check_mode, or an earlier one returns."""
    while node in up:
        child, node = node, up[node]
        if isinstance(node, ast.If) and "check_mode" in ast.unparse(node.test):
            return True
        for statement in getattr(node, "body", []) if isinstance(getattr(node, "body", None), list) else []:
            if statement is child:
                break
            if isinstance(statement, ast.If) and "check_mode" in ast.unparse(statement.test):
                if "exit_json" in ast.unparse(statement) or isinstance(statement.body[-1], ast.Return):
                    return True
    return False


def function_of(node, up):
    while node in up:
        node = up[node]
        if isinstance(node, ast.FunctionDef):
            return node.name
    return None


def unguarded_writes(source):
    tree = ast.parse(source)
    up = parents(tree)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    found = []
    for call in calls:
        name = ast.unparse(call.func).rsplit(".", 1)[-1]
        if name not in ("call", "job") or not call.args or not isinstance(call.args[0], ast.Constant):
            continue
        method = str(call.args[0].value)
        # jail.fstab reads or writes depending on its "action" argument.
        if method == "jail.fstab" and "'LIST'" in ast.unparse(call):
            continue
        if method.rsplit(".", 1)[-1] in READS or "choices" in method or guarded(call, up):
            continue
        # Helper function: look at where it is called from.
        helper = function_of(call, up)
        callers = [c for c in calls if isinstance(c.func, ast.Name) and c.func.id == helper]
        if helper == "main" or not callers or not all(guarded(c, up) for c in callers):
            found.append(f"line {call.lineno}: {method}")
    return found


@pytest.mark.parametrize("module", MODULES, ids=lambda p: p.stem)
def test_no_write_in_check_mode(module):
    assert unguarded_writes(module.read_text(encoding="utf-8")) == []


def test_the_check_sees_a_faulty_module():
    faulty = "def main():\n    if changed:\n        mw.call('user.update', 1)\n"
    assert unguarded_writes(faulty) == ["line 3: user.update"]
