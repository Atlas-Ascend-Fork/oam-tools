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

# ruff: noqa: E501  # long lines

# pylint: disable=protected-access,redefined-outer-name,attribute-defined-outside-init,unused-argument,broad-exception-caught,unused-import,unused-variable,redefined-builtin,reimported,no-member,function-redefined,possibly-used-before-assignment,no-self-argument,too-many-function-args,unexpected-keyword-arg,no-value-for-parameter  # pytest fixture/mock patterns

import subprocess


from common.const import ADDR2LINE_TIMEOUT
from testcase.conftest import AssertTest

import sys
from pathlib import Path

ASYS_SRC = Path(__file__).resolve().parents[5] / "src" / "asys"
sys.path.insert(0, str(ASYS_SRC))

from collect.stackcore import stackcore_collect  # noqa: E402


def setup_module():
    print("TestStackcoreAddr2lineTimeout ut test start.")  # noqa: T201  # test diagnostic output


def teardown_module():
    print("TestStackcoreAddr2lineTimeout ut test finish.")  # noqa: T201  # test diagnostic output


class TestStackcoreAddr2lineTimeout(AssertTest):
    def test_addr2line_timeout_budget_is_one_minute(self):
        # #399 已拍板的超时规格：addr2line 命令超时 1 分钟
        self.assertTrue(ADDR2LINE_TIMEOUT == 60)

    def test_get_source_location_passes_the_budget(self, monkeypatch):
        # 超时预算必须真的传给 subprocess.check_output：不传的话挂死的
        # addr2line 把解析线程永久阻塞（#399 清单 #4）。
        seen = {}

        def fake_check_output(*args, **kwargs):
            seen.update(kwargs)
            return b"main\n??:?\n"

        monkeypatch.setattr(
            stackcore_collect.subprocess, "check_output", fake_check_output
        )
        parser = stackcore_collect.ParseStackCore([])
        parser.get_source_location("/lib/libc.so", 4096)
        self.assertTrue(seen.get("timeout") == ADDR2LINE_TIMEOUT)

    def test_get_source_location_timeout_degrades_to_empty(self, mocker, caplog):
        # 挂死的 addr2line：TimeoutExpired 走既有"该 so 解析失败"降级路径
        # 返回 []，告警文本与其他异常同构（按异常类型去重）。
        caplog.set_level("DEBUG")

        query = mocker.patch.object(
            stackcore_collect.subprocess,
            "check_output",
            side_effect=[
                subprocess.TimeoutExpired(cmd="addr2line", timeout=60),
                b"truncated\n",
                b"??\n??:0\n",
            ],
        )
        parser = stackcore_collect.ParseStackCore([])
        parser.file = "stackcore.txt"

        assert parser.get_source_location("/lib/libc.so", 4096) == []
        assert "cannot be parsed by addr2line" in caplog.text
        assert "error: TimeoutExpired." in caplog.text
        assert parser.get_source_location("/lib/libc.so", 4096) == []
        assert parser.get_source_location("/lib/libc.so", 4096) == ["??", "??:0"]
        assert parser.get_source_location("/lib/libc.so", 4096) == ["??", "??:0"]
        assert query.call_count == 3

    def test_readelf_probe_passes_the_budget(self, mocker, tmp_path):
        binary = tmp_path / "libc.so"
        binary.touch()
        probe = mocker.patch.object(
            stackcore_collect, "run_cmd_output", return_value=(True, "Type: DYN")
        )
        mocker.patch.object(
            stackcore_collect.subprocess, "check_output", return_value=b"main\n??:?\n"
        )
        parser = stackcore_collect.ParseStackCore([])
        line = f"0 00007f 00007f {binary}\n"
        assert parser.parse_line(0, line, [line], {})
        assert probe.call_args[1]["timeout"] == ADDR2LINE_TIMEOUT
