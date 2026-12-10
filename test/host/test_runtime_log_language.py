# Copyright (c) 2026 Huawei Technologies Co., Ltd.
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
"""Runtime output of the perf-breakdown scripts must stay English-only.

The Chinese report prose is a product decision; what must not happen is a
diagnostic that mixes both languages, because downstream tools and tests key on
the English text.
"""

import json
import importlib.util
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/cann-perf-breakdown/1-perf-breakdown/scripts"
FIXTURE = (
    ROOT
    / "skills/cann-perf-breakdown/2-adapt-breakdown-to-ui-json/tests/fixtures/synthetic"
)
CJK = re.compile(r"[\u4e00-\u9fff]")


def _run(script, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


def _load(script):
    spec = importlib.util.spec_from_file_location(
        "runtime_log_script", SCRIPTS / script
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_diagnosis_cell_and_empty_fallback_are_english():
    module = _load("compute_metrics.py")
    rendered = module.render_findings(
        [{"text": "gap bubbles (gap=80%)"}, {"text": "low utilization (20%)"}]
    )
    assert rendered == "gap bubbles (gap=80%); low utilization (20%)"
    empty = module.compute_node_metrics([], [])
    assert empty["diagnosis"] == "no operators"


def test_findings_output_and_log_are_english_only(tmp_path):
    findings = tmp_path / "findings.json"
    report = tmp_path / "report.md"
    result = _run(
        "compute_metrics.py",
        "-r",
        FIXTURE / "raw_ops.json",
        "-c",
        FIXTURE / "analysis_config_v2.json",
        "-o",
        report,
        "--findings-out",
        findings,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # The success log is the runtime output a user reads.
    assert not CJK.search(result.stdout)
    assert not CJK.search(result.stderr)
    # The structured findings file is machine-read; its envelope must be English
    # too, while the advice table itself may stay in its source language.
    doc = json.loads(findings.read_text(encoding="utf-8"))
    assert not CJK.search(doc["advisory_note"])
    for node in doc["nodes"]:
        for finding in node["findings"]:
            assert not CJK.search(finding["text"])
    # The rendered diagnosis column joins the English findings with an ASCII
    # separator, so the cell stays in one language. Advice prose comes from the
    # Chinese reference table and is out of scope here.
    text = report.read_text(encoding="utf-8")
    assert "gap bubbles (gap=" in text and "low utilization (" in text
    diagnosis_cells = [
        line.rsplit("|", 2)[-2]
        for line in text.splitlines()
        if line.startswith("| ") and "gap bubbles" in line
    ]
    assert diagnosis_cells
    for cell in diagnosis_cells:
        assert "；" not in cell
        assert not CJK.search(cell)


@pytest.mark.parametrize(
    "status,expected",
    [
        ("passed_with_warnings", "status=passed_with_warnings"),
        ("exploratory", "status=exploratory"),
    ],
)
def test_validation_gate_error_is_english_only(tmp_path, status, expected):
    raw = json.loads((FIXTURE / "raw_ops.json").read_text(encoding="utf-8"))
    config = json.loads(
        (FIXTURE / "analysis_config_v2.json").read_text(encoding="utf-8")
    )
    raw_path = tmp_path / "raw.json"
    config_path = tmp_path / "config.json"
    validation_path = tmp_path / "validation.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    validation_path.write_text(
        json.dumps(
            {"status": status, "error_count": 0, "warning_count": 1, "checks": []}
        ),
        encoding="utf-8",
    )
    result = _run(
        "generate_report.py",
        "-r",
        raw_path,
        "-c",
        config_path,
        "--validation-report",
        validation_path,
    )
    assert result.returncode == 1
    assert expected in result.stderr
    assert not CJK.search(result.stderr)
    assert not result.stdout


@pytest.mark.parametrize(
    "content,expected",
    [
        (None, "cannot read the validation report"),
        ("{not json", "cannot read the validation report"),
        ("[]", "must contain a JSON object"),
    ],
)
def test_unreadable_validation_report_names_the_cause(tmp_path, content, expected):
    raw = json.loads((FIXTURE / "raw_ops.json").read_text(encoding="utf-8"))
    config = json.loads(
        (FIXTURE / "analysis_config_v2.json").read_text(encoding="utf-8")
    )
    raw_path = tmp_path / "raw.json"
    config_path = tmp_path / "config.json"
    validation_path = tmp_path / "validation.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    if content is not None:
        validation_path.write_text(content, encoding="utf-8")
    result = _run(
        "generate_report.py",
        "-r",
        raw_path,
        "-c",
        config_path,
        "--validation-report",
        validation_path,
    )
    assert result.returncode == 1
    assert expected in result.stderr
    # The path names the file the user passed, so the message is actionable.
    assert str(validation_path) in result.stderr
    assert not CJK.search(result.stderr)
