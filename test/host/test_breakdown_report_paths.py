# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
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
"""Check both output paths before the report writer opens either file."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/generate_report.py"
)


@pytest.mark.parametrize(
    "paths",
    [
        ["-o", "trace.json"],
        ["-o", "report.html", "--html"],
        ["-o", "report.md", "--html", "--html-output", "alias"],
    ],
)
def test_report_path_collision(tmp_path, paths):
    trace = tmp_path / "trace.json"
    config = tmp_path / "config.json"
    trace.write_text(
        json.dumps(
            {
                "step_id": 1,
                "total_duration_us": 10,
                "kernel_count": 1,
                "operators": [{"index": 0, "name": "Add", "duration_us": 10}],
            }
        ),
        encoding="utf-8",
    )
    config.write_text(
        json.dumps({"model_name": "Model", "layer_types": {}, "layer_structure": {}}),
        encoding="utf-8",
    )
    os.link(config, tmp_path / "alias")
    before = trace.read_bytes(), config.read_bytes()
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(trace), str(config), *paths],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "report output conflicts" in result.stderr
    assert (trace.read_bytes(), config.read_bytes()) == before
    assert not (tmp_path / "report.md").exists()
    assert not (tmp_path / "report.html").exists()


@pytest.mark.parametrize("html_output", [None, "RESULT.html"])
def test_report_names_follow_directory_case_rules(tmp_path, html_output):
    marker = tmp_path / "Marker"
    marker.touch()
    insensitive = (tmp_path / "marker").exists()
    (tmp_path / "config").write_text(
        json.dumps({"model_name": "Model", "layer_types": {}, "layer_structure": {}}),
        encoding="utf-8",
    )
    (tmp_path / "trace").write_text(
        json.dumps(
            {
                "step_id": 1,
                "total_duration_us": 10,
                "kernel_count": 1,
                "operators": [{"index": 0, "name": "Add", "duration_us": 10}],
            }
        ),
        encoding="utf-8",
    )
    args = [
        sys.executable,
        str(SCRIPT),
        "trace",
        "config",
        "-o",
        "result.HTML",
        "--html",
    ]
    html_name = html_output or "result.html"
    if html_output:
        args.extend(["--html-output", html_output])
    result = subprocess.run(
        args, cwd=tmp_path, text=True, capture_output=True, check=False
    )
    if insensitive:
        assert result.returncode == 1
        assert "report output conflicts" in result.stderr
        assert "result.HTML" in result.stderr
        assert html_name in result.stderr
        assert not (tmp_path / "result.HTML").exists()
        assert not (tmp_path / html_name).exists()
    else:
        assert result.returncode == 0
        assert (tmp_path / "result.HTML").read_text(encoding="utf-8").startswith("# ")
        assert "<html" in (tmp_path / html_name).read_text(encoding="utf-8").lower()
