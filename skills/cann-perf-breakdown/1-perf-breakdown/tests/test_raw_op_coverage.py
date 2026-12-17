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
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).parents[1] / "scripts" / "check_op_coverage.py"


@pytest.mark.parametrize("repeat", [False, True])
def test_raw_index_collision_cannot_hide_main_compute(tmp_path, repeat):
    config = tmp_path / "config.json"
    trace = tmp_path / "raw_ops.json"
    config.write_text(json.dumps({
        "schema_version": 2,
        "excluded_profiler_ops": [
            {"op_indices": [0, 1], "reason_code": "memcpy", "evidence": "trace"}
        ],
    }), encoding="utf-8")
    ops = [{"index": 1, "normalized_name": "MatMul"}]
    if repeat:
        ops.append({"repeat": True, "first_index": 0, "count": 2, "normalized_name": "Memcpy"})
    else:
        ops.extend({"index": i, "normalized_name": "Memcpy"} for i in (0, 1))
    trace.write_text(json.dumps({"operators": ops}), encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "-c", str(config), "-r", str(trace), "--json"],
        capture_output=True, text=True, check=False,
    )
    report = json.loads(result.stdout)
    assert result.returncode == 1
    assert [(i["id"], i["node_path"]) for i in report["issues"]] == [("C8", "op_index=1")]
