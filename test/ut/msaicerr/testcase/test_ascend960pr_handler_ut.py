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

import sys

from conftest import MSAICERR_PATH, CommonAssert

sys.path.append(MSAICERR_PATH)

from ms_interface.ascend960pr.ascend960pr_handler import Ascend960prHandler
from ms_interface.ascend_handler import AscendHandlerBase


class TestAscend960prHandlerMethods(CommonAssert):
    def test_class_is_subclass_of_ascend_handler_base(self):
        assert issubclass(Ascend960prHandler, AscendHandlerBase)

    def test_handle_chip_pre_value(self):
        self.assertEqual(Ascend960prHandler.handle_chip_pre, "Ascend960PR")

    def test_compile_chip_defaults_to_self(self):
        # 960PR 编译芯片即自身，不像 Ascend350 那样复用母片
        assert Ascend960prHandler.compile_chip is None
        self.assertEqual(Ascend960prHandler().get_compile_chip(), "Ascend960PR")

    def test_is_chip_handler_match(self):
        handler = Ascend960prHandler()
        result = handler.is_chip_handler("Ascend960PR")
        assert result

    def test_is_chip_handler_partial_match(self):
        handler = Ascend960prHandler()
        result = handler.is_chip_handler("Ascend960PRB1")
        assert result

    def test_is_chip_handler_no_match(self):
        handler = Ascend960prHandler()
        result = handler.is_chip_handler("Ascend910B1")
        assert not result

    def test_is_chip_handler_rejects_ascend960dt(self):
        # 960PR 与 960DT 为不同型号，不得互相命中
        handler = Ascend960prHandler()
        result = handler.is_chip_handler("Ascend960DT")
        assert not result

    def test_is_chip_handler_rejects_bare_ascend960(self):
        # 编译器只接受 960PR / 960DT 这样的完整型号入参，裸 960 不在支持列表中，
        # 故前缀不能退化为 960
        handler = Ascend960prHandler()
        result = handler.is_chip_handler("Ascend960")
        assert not result

    def test_instance_of_ascend_handler_base(self):
        handler = Ascend960prHandler()
        assert isinstance(handler, AscendHandlerBase)

    def test_run_dirty_ub_compiles_with_ascend960pr(self, mocker, tmp_path):
        # 单算子复跑：soc_version 与编译芯片都是 Ascend960PR
        mock_compile_op = mocker.patch("ms_interface.ascend_handler.CompileOP")
        mock_instance = mock_compile_op.return_value
        mock_instance.get_ub_size.return_value = 0

        handler = Ascend960prHandler()
        configs = {"compile_temp_dir": str(tmp_path / "compile")}
        result = handler.run_dirty_ub(configs, "Ascend960PRB1", 0)
        assert not result
        call_args = mock_compile_op.call_args[0]
        self.assertEqual(call_args[3], "Ascend960PRB1")
        self.assertEqual(call_args[4], "Ascend960PR")

    def test_get_compile_file_compiles_with_ascend960pr(self, mocker, tmp_path):
        # 标杆算子编译：soc_version 为 Ascend960PR，编译芯片同为 Ascend960PR
        mock_compile_op = mocker.patch("ms_interface.ascend_handler.CompileOP")
        mock_instance = mock_compile_op.return_value
        mock_instance.get_compile_file.return_value = (
            str(tmp_path / "test.bin"),
            str(tmp_path / "test.json"),
        )

        handler = Ascend960prHandler()
        build_result = handler.get_compile_file("Ascend960PRB1", str(tmp_path))
        self.assertEqual(build_result[0], str(tmp_path / "test.bin"))
        call_args = mock_compile_op.call_args[0]
        self.assertEqual(call_args[0], "AddCustom")
        self.assertEqual(call_args[3], "Ascend960PRB1")
        self.assertEqual(call_args[4], "Ascend960PR")
