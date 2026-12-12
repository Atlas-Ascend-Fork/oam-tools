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

import re
import sys
from argparse import Namespace
from pathlib import Path


ASYS_SRC = Path(__file__).resolve().parents[5] / "src" / "asys"
sys.path.insert(0, str(ASYS_SRC))

from common.const import RetCode  # noqa: E402
from common.task_common import create_out_timestamp_dir  # noqa: E402
from params import ParamDict  # noqa: E402


def test_create_out_timestamp_dir_reports_the_path_when_creation_fails(
    mocker, tmp_path, caplog
):
    args = Namespace(
        subparser_name="analyze",
        r="coretrace",
        path=None,
        file=None,
        exe_file=None,
        core_file=None,
        symbol=None,
        symbol_path=str(tmp_path),
        reg=0,
        d=0,
        output=str(tmp_path),
    )
    ParamDict().set_args(args)
    mocker.patch("common.task_common.f.create_dir", return_value=False)

    assert create_out_timestamp_dir() == RetCode.ARG_CREATE_DIR_FAILED

    # The failing directory is named in a complete sentence.
    assert re.search(
        rf"Failed to create asys output directory {re.escape(str(tmp_path))}/\S+\.",
        caplog.text,
    )
