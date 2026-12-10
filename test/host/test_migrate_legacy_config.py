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

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/migrate_config.py"
)


def run_migration(config, output):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "-c", str(config), "-o", str(output)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("layer_types", "field"),
    [
        ([], "layer_types"),
        ({"attn": 5}, "layer_types['attn']"),
        ({"attn": {"layer_indices": "1"}}, "layer_types['attn'].layer_indices"),
        ({"attn": {"layer_indices": [1, "a"]}}, "layer_types['attn'].layer_indices"),
        ({"attn": {"layer_indices": [-1]}}, "layer_types['attn'].layer_indices"),
    ],
)
def test_malformed_layer_types_report_the_field(tmp_path, layer_types, field):
    config = tmp_path / "analysis_config.json"
    config.write_text(json.dumps({"layer_types": layer_types}), encoding="utf-8")
    output = tmp_path / "migrated.json"
    output.write_bytes(b"existing output")

    result = run_migration(config, output)

    assert result.returncode == 2, result.stderr
    assert str(config) in result.stderr
    assert field in result.stderr
    assert "Traceback" not in result.stderr
    assert output.read_bytes() == b"existing output"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_legacy_config_accepts_bom_and_preserves_migration(tmp_path, encoding):
    config = tmp_path / "analysis_config.json"
    config.write_text(
        json.dumps(
            {
                "layer_types": {"attn": {"layer_indices": [3, 0, 1]}, "mlp": {}},
                "notes": "正常配置",
            }
        ),
        encoding=encoding,
    )
    output = tmp_path / "migrated.json"

    result = run_migration(config, output)

    assert result.returncode == 0, result.stderr
    rendered = output.read_text(encoding="utf-8")
    migrated = json.loads(rendered)
    assert "正常配置" in rendered
    assert migrated["schema_version"] == 2
    assert migrated["migration"]["status"] == "legacy_unverified"
    assert migrated["architecture"]["num_main_layers"] == 3
    groups = migrated["architecture"]["layer_groups"]
    assert [group["model_layer_indices"] for group in groups] == [[0, 1, 3], []]
    assert [entry["invocation_index"] for entry in migrated["trace_instances"]] == [
        0,
        1,
        2,
    ]


@pytest.mark.parametrize(
    ("source", "exit_code", "message"),
    [
        ('{"layer_types":', 2, "cannot read config"),
        ("[]", 2, "root must be a JSON object"),
        ('{"schema_version": 2}', 1, "already schema v2"),
    ],
)
def test_unusable_source_does_not_change_existing_output(
    tmp_path, source, exit_code, message
):
    config = tmp_path / "analysis_config.json"
    config.write_text(source, encoding="utf-8")
    output = tmp_path / "migrated.json"
    output.write_bytes(b"existing output")

    result = run_migration(config, output)

    assert result.returncode == exit_code, result.stderr
    assert message in result.stderr
    if exit_code == 2:
        assert str(config) in result.stderr
    assert "Traceback" not in result.stderr
    assert output.read_bytes() == b"existing output"


def test_parser_recursion_error_leaves_output_intact(tmp_path, monkeypatch, capsys):
    config = tmp_path / "analysis_config.json"
    config.write_text("{}", encoding="utf-8")
    output = tmp_path / "migrated.json"
    output.write_bytes(b"existing output")

    def recursion_error(_stream):
        raise RecursionError("maximum JSON nesting exceeded")

    monkeypatch.setattr(json, "load", recursion_error)
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPT), "-c", str(config), "-o", str(output)]
    )

    with pytest.raises(SystemExit) as error:
        runpy.run_path(str(SCRIPT), run_name="__main__")

    stderr = capsys.readouterr().err
    assert error.value.code == 2
    assert str(config) in stderr
    assert "cannot read config" in stderr
    assert output.read_bytes() == b"existing output"


@pytest.mark.parametrize("existing_output", [False, True])
def test_invalid_output_encoding_leaves_destination_intact(tmp_path, existing_output):
    config = tmp_path / "analysis_config.json"
    config.write_text(json.dumps({"notes": "\ud800"}), encoding="utf-8")
    output = tmp_path / "migrated.json"
    if existing_output:
        output.write_bytes(b"existing output")

    result = run_migration(config, output)

    assert result.returncode == 2, result.stderr
    assert str(output) in result.stderr
    assert "cannot write output" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
    if existing_output:
        assert output.read_bytes() == b"existing output"
    else:
        assert not output.exists()


@pytest.mark.parametrize("output_is_directory", [False, True])
def test_unwritable_output_reports_its_path(tmp_path, output_is_directory):
    config = tmp_path / "analysis_config.json"
    config.write_text("{}", encoding="utf-8")
    output = tmp_path / "missing" / "migrated.json"
    if output_is_directory:
        output = tmp_path

    result = run_migration(config, output)

    assert result.returncode == 2, result.stderr
    assert str(output) in result.stderr
    assert "cannot write output" in result.stderr
    assert "Traceback" not in result.stderr
    assert not result.stdout
