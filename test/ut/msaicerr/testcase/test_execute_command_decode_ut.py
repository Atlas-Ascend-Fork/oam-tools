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

"""execute_command/get_inquire_result 对子进程非 UTF-8 输出的容错解码。"""

import sys

from ms_interface import utils


WRITE_NON_UTF8 = (
    "import sys; sys.stdout.buffer.write(b'task failed \\xff\\xfe'); "
    "sys.stderr.buffer.write(b'\\xff warn')"
)
WRITE_NON_UTF8_MATCHABLE = (
    "import sys; sys.stdout.buffer.write(b'prefix \\xff\\xfe device_id=0 suffix')"
)


def test_execute_command_tolerates_non_utf8_output():
    status, data = utils.execute_command([sys.executable, "-c", WRITE_NON_UTF8])
    assert status == 0
    assert "task failed" in data
    assert "warn" in data
    assert "�" in data


def test_execute_command_tolerates_non_utf8_stderr_with_file_out(tmp_path):
    output = tmp_path / "stdout.txt"
    command = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.write('output'); "
        "sys.stderr.buffer.write(b'\\xff warn')",
    ]
    status, data = utils.execute_command(command, file_out=str(output))
    assert status == 0
    assert "warn" in data
    assert output.read_text() == "output"


def test_get_inquire_result_tolerates_non_utf8_output():
    cmd = [sys.executable, "-c", WRITE_NON_UTF8_MATCHABLE]
    assert utils.get_inquire_result(cmd, r"device_id=(\d+)") == ["0"]
