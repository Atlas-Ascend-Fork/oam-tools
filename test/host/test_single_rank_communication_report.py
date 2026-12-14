#!/usr/bin/env python3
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
"""Check the communication section against the public analysis_data.json example."""

import json
from pathlib import Path
import subprocess
import sys

import pytest


SKILL_DIR = Path(__file__).resolve().parents[2] / "skills/cann-npu-perfanalysis"
GENERATOR = SKILL_DIR / "references/generate_html.py"


@pytest.mark.parametrize(
    ("single_rank", "bandwidth", "elapsed", "visible", "hidden"),
    [
        (
            True,
            0.0,
            16.3,
            ("跨 Rank 带宽不可用", "16.3 ms"),
            ("RDMA 带宽", "0.00 GB/s"),
        ),
        (False, 18.75, 0.0, ("18.75 GB/s", "0 ms"), ("跨 Rank 带宽不可用",)),
        (False, 0.0, None, ("0.00 GB/s",), ("最大通信耗时",)),
    ],
)
def test_communication_metrics(
    tmp_path, single_rank, bandwidth, elapsed, visible, hidden
):
    communication = {"single_rank": single_rank, "bandwidth": {"RDMA": bandwidth}}
    if elapsed is not None:
        communication["max_elapse_ms"] = elapsed
    source = tmp_path / "analysis_data.json"
    report = tmp_path / "report.html"
    source.write_text(
        json.dumps({"communication_efficiency": communication}), encoding="utf-8"
    )
    subprocess.run(
        [sys.executable, str(GENERATOR), str(source), str(report)], check=True
    )
    rendered = report.read_text(encoding="utf-8")
    for value in visible:
        assert value in rendered
    for value in hidden:
        assert value not in rendered
