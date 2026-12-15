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

# ruff: noqa: E501, S607, PLR0915, PLR6301, PLR1722  # test mock methods, partial paths, long lines

# pylint: disable=protected-access,redefined-outer-name,attribute-defined-outside-init,unused-argument,broad-exception-caught,unused-import,unused-variable,redefined-builtin,reimported,no-member,function-redefined,possibly-used-before-assignment,no-self-argument,too-many-function-args,unexpected-keyword-arg,no-value-for-parameter  # pytest fixture/mock/cleanup patterns

from testcase.conftest import CONF_SRC_PATH

from common import get_project_conf, get_ascend_home, get_log_conf_path
from ..conftest import AssertTest


def setup_module():
    print("TestPath ut test start.")  # noqa: T201  # test diagnostic output


def teardown_module():
    print("TestPath ut test finish.")  # noqa: T201  # test diagnostic output


class TestPath(AssertTest):
    def test_get_project_root(self, mocker):
        mocker.patch("os.path.abspath", return_value="./")
        self.assertTrue(get_project_conf() == CONF_SRC_PATH + "conf")

    def test_get_project_conf_skips_regular_file(self, mocker, tmp_path):
        (tmp_path / "conf").write_text("unrelated file", encoding="utf-8")
        expected = tmp_path / "layout" / "conf"
        expected.mkdir(parents=True)
        mocker.patch("sys.argv", [str(tmp_path / "asys")])
        mocker.patch(
            "common.path.__file__", str(expected.parent / "asys/common/path.py")
        )
        self.assertTrue(get_project_conf() == str(expected))

    def test_get_ascend_home(self, mocker):
        mocker.patch("os.getenv", return_value=None)
        self.assertTrue(get_ascend_home() == "/usr/local/Ascend")
        mocker.patch("os.getenv", return_value="/usr/local/Ascend/latest/toolkit")
        self.assertTrue(get_ascend_home() == "/usr/local/Ascend")
        mocker.patch(
            "os.getenv",
            return_value="/usr/local/Ascend/latest/toolkit:/home/wangxu/Ascend/latest/toolkit",
        )
        self.assertTrue(get_ascend_home() == "/usr/local/Ascend")

    def test_get_log_conf_path(self):
        get_log_conf_path("slog")
        get_log_conf_path("bbox")
