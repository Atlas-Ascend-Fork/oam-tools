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
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/adapt_op_summary.py"
)


def adapt(work, start, duration):
    (work / "marks.json").write_text(
        '{"steps":[{"step":0,"start_us":10,"end_us":20}],"decode_window_us":[10,20]}',
        encoding="utf-8",
    )
    (work / "summary.csv").write_text(
        "Op Name,OP Type,Task Type,Task Start Time(us),Task Duration(us),Task Wait Time(us)\n"
        f"entry,GatherV2,AI_CORE,10,1,0\nop,Add,AI_CORE,{start},{duration},0\n",
        encoding="utf-8",
    )
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--step-marks",
            "marks.json",
            "--op-summary",
            "summary.csv",
            "--output",
            "out.csv",
            "--metadata",
            "meta.json",
        ],
        cwd=work,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.parametrize("start", ["NaN", "inf", "-inf", "bad"])
def test_unusable_start_is_outside_steps(tmp_path, start):
    result = adapt(tmp_path, start, "5")
    assert result.returncode == 0, result.stderr
    meta = json.loads((tmp_path / "meta.json").read_text(encoding="utf-8"))
    assert meta["assigned_rows"] == meta["outside_decode_step_rows"] == 1
    assert meta["per_step"][0]["kernel_sum_us"] == 1


@pytest.mark.parametrize("duration", ["NaN", "inf", "-inf", "-1"])
def test_invalid_step_duration_is_rejected(tmp_path, duration):
    result = adapt(tmp_path, "12", duration)
    assert result.returncode != 0
    assert "invalid Task Duration(us) at line 3" in result.stderr
    assert not (tmp_path / "meta.json").exists()
