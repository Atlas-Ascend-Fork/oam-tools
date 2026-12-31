# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import incremental_codecheck as codecheck  # noqa: E402


def run_ruff(monkeypatch, stdout, status=1, stderr=""):
    result = codecheck.subprocess.CompletedProcess([], status, stdout, stderr)
    monkeypatch.setattr(codecheck.subprocess, "run", lambda *args, **kwargs: result)
    return codecheck.ruff_msgs("dir:a.py")


def test_ruff_preserves_rows_with_warning_lines(monkeypatch):
    output = (
        "warning: deprecated option [tool.ruff]\n"
        '[{"location":{"row":7},"code":"T201","message":"print [x]"}]\n'
        "warning: ignored [option]"
    )
    assert run_ruff(monkeypatch, output) == [(7, "T201 print [x]")]


def test_ruff_handles_missing_rule_and_no_diagnostics(monkeypatch):
    output = '[{"location":{"row":2},"code":null,"message":"bad syntax"}]'
    assert run_ruff(monkeypatch, output) == [(2, "invalid-syntax bad syntax")]
    assert run_ruff(monkeypatch, "[]", 0) == []
    assert run_ruff(monkeypatch, "", 0) == []


@pytest.mark.parametrize(
    "output",
    [
        '[{"message":"missing location"}]',
        '[{"location":null,"message":"null location"}]',
        '[{"location":{"row":0},"message":"invalid row"}]',
        '[{"location":{"row":true},"message":"boolean row"}]',
        '[{"location":{"row":1}}]',
        "[]",
        "{}",
        "[]\n[]",
        "not JSON [broken]",
    ],
)
def test_unusable_ruff_diagnostics_cannot_pass(monkeypatch, output):
    with pytest.raises(RuntimeError):
        run_ruff(monkeypatch, output)


@pytest.mark.parametrize(
    "report",
    [
        "not JSON",
        "{}",
        "[null]",
        '[{"location":{}}]',
        '[{"location":{"row":2}}]',
    ],
)
def test_invalid_report_includes_tool_context(monkeypatch, report):
    with pytest.raises(RuntimeError) as failure:
        run_ruff(monkeypatch, report, stderr="diagnostic unavailable")
    message = str(failure.value)
    assert "dir:a.py" in message
    assert "exit=1" in message
    assert "stderr='diagnostic unavailable'" in message
    assert f"stdout={report!r}" in message


def test_report_previews_are_bounded_and_single_line(monkeypatch):
    text = "start\n" + "x" * 5000 + "end"
    with pytest.raises(RuntimeError) as failure:
        run_ruff(monkeypatch, text, status=0, stderr=text)
    message = str(failure.value)
    assert "exit=0" in message
    assert message.count("start") == 2
    assert "end" not in message
    assert len(message.splitlines()) == 1
    assert len(message.encode()) < 1024


@pytest.mark.parametrize("status", [1, 2, -9])
def test_ruff_execution_failure_without_diagnostics(monkeypatch, status):
    with pytest.raises(RuntimeError, match=f"exit={status}"):
        run_ruff(monkeypatch, "", status=status)
