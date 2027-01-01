"""The service module, run for real against a fake ``midclt``."""

import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).parents[2]
FAKE = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(sys.argv[2] + "\\n")
if sys.argv[2] == "service.query":
    print(json.dumps([{"id": 1, "service": "ssh", "enable": False, "state": "STOPPED", "pids": []}]))
elif os.environ.get("FAKE_FAIL"):
    print("[EFAULT] port already in use"); sys.exit(1)
else:
    print("true")
"""


@pytest.fixture
def run(tmp_path):
    package = tmp_path / "ansible_collections" / "arensb"
    package.mkdir(parents=True)
    (package / "truenas").symlink_to(ROOT)
    fake = tmp_path / "bin" / "midclt"
    fake.parent.mkdir()
    fake.write_text(FAKE)
    fake.chmod(0o755)
    log = tmp_path / "log"

    def _run(fail=False, **params):
        env = os.environ | {"PATH": f"{fake.parent}:{os.environ['PATH']}", "PYTHONPATH": str(tmp_path), "FAKE_LOG": str(log)}
        if fail:
            env["FAKE_FAIL"] = "1"
        log.write_text("")
        # ansible-core >= 2.19 wants a serialization profile with the arguments.
        code = (
            "import json,sys; from ansible.module_utils import basic; "
            "basic._ANSIBLE_ARGS=sys.argv[1].encode(); basic._ANSIBLE_PROFILE='legacy'; "
            "from ansible_collections.arensb.truenas.plugins.modules import service; service.main()"
        )
        done = subprocess.run(
            [sys.executable, "-c", code, json.dumps({"ANSIBLE_MODULE_ARGS": params})],
            env=env, capture_output=True, text=True, check=False,
        )
        assert done.stdout, done.stderr
        return json.loads(done.stdout), log.read_text().split()

    return _run


def test_start(run):
    result, calls = run(name="ssh", state="started", enabled=True)
    assert result["changed"] and calls == ["service.query", "service.start", "service.update"]


def test_check_mode_only_reads(run):
    result, calls = run(name="ssh", state="started", enabled=True, _ansible_check_mode=True)
    assert result["changed"] and calls == ["service.query"]


def test_nothing_to_do(run):
    result, calls = run(name="ssh", state="stopped", enabled=False)
    assert not result["changed"] and calls == ["service.query"]


@pytest.mark.parametrize("state", ["started", "restarted", "reloaded"])
def test_middleware_error_is_reported(run, state):
    result, _ = run(fail=True, name="ssh", state=state)
    assert result["failed"] and "port already in use" in result["msg"]
