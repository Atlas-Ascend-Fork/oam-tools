#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------

import logging
import subprocess
import sys
from pathlib import Path


ASYS_SRC = Path(__file__).resolve().parents[5] / "src" / "asys"
sys.path.insert(0, str(ASYS_SRC))

from common.log import (  # noqa: E402
    LOG_FORMAT,
    MAX_LOG_BYTES,
    MAX_LOG_LINES,
    MAX_LOG_LINES_UNSAVED,
)
from profiling.asys_profiling import AsysProfiling  # noqa: E402


def _completed(returncode, stdout):
    return subprocess.CompletedProcess(
        args=["bash", "-c", "msprof"], returncode=returncode, stdout=stdout
    )


def _profiling_with_run_result(monkeypatch, returncode, stdout, output_path):
    obj = object.__new__(AsysProfiling)
    obj.period = 10
    obj.output_path = str(output_path)
    monkeypatch.setattr(
        "profiling.asys_profiling.subprocess.run",
        lambda *_args, **_kwargs: _completed(returncode, stdout),
    )
    return obj


def test_run_cmd_returns_true_when_msprof_succeeds(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.INFO)
    obj = _profiling_with_run_result(monkeypatch, 0, "line1\n\nline2\n", tmp_path)

    assert obj._run_cmd("msprof") is True
    messages = [record.getMessage() for record in caplog.records]
    assert "Succeeded in running profiling, output:" in messages
    assert "line1" in messages
    assert "line2" in messages
    # every output line is its own log record, no record contains a line break
    assert all("\n" not in message for message in messages)
    assert "" not in messages


def test_run_cmd_returns_false_when_msprof_fails(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.INFO)
    obj = _profiling_with_run_result(monkeypatch, 1, "msprof failed\n", tmp_path)

    assert obj._run_cmd("msprof") is False
    messages = [record.getMessage() for record in caplog.records]
    assert "Failed to run profiling, command: msprof, ret_code: 1, output:" in messages
    assert "msprof failed" in messages


def test_run_cmd_bounds_output_log_records(monkeypatch, caplog, tmp_path):
    # one over-long line plus 200 normal lines: the log must neither exceed
    # the per-record byte limit nor grow with the number of output lines
    caplog.set_level(logging.INFO)
    stdout = "\n".join(["x" * 5000] + [f"line{i}" for i in range(200)])
    obj = _profiling_with_run_result(monkeypatch, 0, stdout, tmp_path / "result")

    assert obj._run_cmd("msprof") is True

    messages = [record.getMessage() for record in caplog.records][1:]
    assert messages[0] == "Succeeded in running profiling, output:"
    assert len(messages) == 2 + MAX_LOG_LINES
    # the bounded log points to the file that keeps the whole output
    output_file = tmp_path / "result" / "msprof_command_output.log"
    assert messages[-1] == (
        f"... {201 - MAX_LOG_LINES} more lines are omitted. "
        f"Full output is in {output_file}."
    )
    assert output_file.read_text(encoding="utf-8") == stdout
    formatted = [logging.Formatter(LOG_FORMAT).format(r) for r in caplog.records]
    assert all(len(text.encode("utf-8")) <= MAX_LOG_BYTES for text in formatted)


def test_run_cmd_saves_the_whole_msprof_output_when_it_fails(
    monkeypatch, caplog, tmp_path
):
    # msprof reports the real error at the end of its output: the log only keeps
    # the first lines, so the whole output must be kept on disk.
    caplog.set_level(logging.INFO)
    stdout = "\n".join(
        [f"line{i}" for i in range(200)] + ["msprof: real failure reason"]
    )
    obj = _profiling_with_run_result(monkeypatch, 1, stdout, tmp_path / "result")

    assert obj._run_cmd("msprof") is False

    output_file = tmp_path / "result" / "msprof_command_output.log"
    assert output_file.read_text(encoding="utf-8") == stdout


def test_run_cmd_keeps_return_value_when_output_cannot_be_saved(
    monkeypatch, caplog, tmp_path
):
    caplog.set_level(logging.INFO)
    # a directory cannot be created below a regular file
    blocked = tmp_path / "file.txt"
    blocked.write_text("not a directory", encoding="utf-8")
    obj = _profiling_with_run_result(
        monkeypatch, 0, "msprof done\n", blocked / "result"
    )

    assert obj._run_cmd("msprof") is True

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        message.startswith("Failed to save the msprof output") for message in messages
    )
    assert "msprof done" in messages


def test_run_cmd_bounds_output_when_it_cannot_be_saved(monkeypatch, caplog, tmp_path):
    # when the output cannot be saved to a file, the log keeps more lines than
    # the normal cap but still stays bounded
    caplog.set_level(logging.INFO)
    lines = [f"line{i}" for i in range(600)] + ["msprof: real failure reason"]
    blocked = tmp_path / "file.txt"
    blocked.write_text("not a directory", encoding="utf-8")
    obj = _profiling_with_run_result(
        monkeypatch, 0, "\n".join(lines), blocked / "result"
    )

    assert obj._run_cmd("msprof") is True

    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 4 + MAX_LOG_LINES_UNSAVED
    assert messages[3:] == lines[:MAX_LOG_LINES_UNSAVED] + [
        f"... {len(lines) - MAX_LOG_LINES_UNSAVED} more lines are omitted."
    ]


def test_run_cmd_captures_the_stderr_of_msprof(monkeypatch, tmp_path):
    # msprof may report its failure on stderr: stderr must be captured as
    # well, so that it is logged and saved together with stdout.
    seen = {}

    def fake_run(*_args, **kwargs):
        seen.update(kwargs)
        return _completed(1, "error reported on stderr")

    monkeypatch.setattr("profiling.asys_profiling.subprocess.run", fake_run)
    obj = object.__new__(AsysProfiling)
    obj.period = 10
    obj.output_path = str(tmp_path)

    assert obj._run_cmd("msprof") is False

    assert seen["stderr"] == subprocess.STDOUT
