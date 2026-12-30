# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Python that the app does use: Yahoo's figures and the box for programs a model writes."""

import json
import subprocess
import sys

import pytest

from marmalade import helper, sandbox

boxed = pytest.mark.skipif(not sandbox.available(), reason="needs the sealed Python")


@boxed
def test_python_runs_in_a_sandbox() -> None:
    assert sandbox.run_python("print(sum(range(5)))").output == "10"
    assert not sandbox.run_python("open('/home/x', 'w')").ok
    assert not sandbox.run_python("import urllib.request as u; u.urlopen('http://1.1.1.1')").ok
    for escape in ("open('/lib/x', 'w')", "open('/lib/../../etc/passwd')", "import os; os.fork()"):
        assert not sandbox.run_python(escape).ok
    endless = sandbox.run_python("while True: pass", timeout=0.5)
    assert (endless.ok, endless.reason) == (False, "timed out")
    assert not sandbox.run_python("import time; time.sleep(60)", timeout=0.5).ok
    assert sandbox.run_python("while True: print('x' * 9999)").reason == "printed too much"
    assert sandbox.run_python("x = 'x' * (1 << 30)").reason == "used too much memory"


@boxed
def test_jobs_are_answered_by_their_number() -> None:
    jobs = [("run", ["print(6 * 7)"]), ("run", ["print(1 / 0)"]), ("nonsense", [])]
    with subprocess.Popen(
        [sys.executable, "-m", "marmalade.helper"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as running:
        assert running.stdin and running.stdout
        for number, (what, given) in enumerate(jobs):
            print(json.dumps({"id": number, "what": what, "given": given}), file=running.stdin)
        running.stdin.flush()
        answers = {}
        for _ in jobs:
            answer = json.loads(running.stdout.readline())
            answers[answer["id"]] = answer
    assert answers[0]["value"] == {"output": "42", "ok": True}
    assert not answers[1]["value"]["ok"] and "ZeroDivisionError" in answers[1]["value"]["output"]
    assert "AttributeError" in answers[2]["error"]


def test_only_what_json_has_a_word_for_is_sent() -> None:
    given = {1: float("nan"), "a": (1.5, None, True), "b": {"c": b"x"}}
    assert helper.plain(given) == {"1": None, "a": [1.5, None, True], "b": {"c": "b'x'"}}
