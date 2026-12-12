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

import os.path
import subprocess

import pytest
from pathlib import Path


from common.const import RetCode
import diagnose.asys_diagnose as asys_diagnose
from diagnose import AsysDiagnose
from params import ParamDict
from ..conftest import AssertTest
from common.device import DeviceInfo
from common.chip_handler import g_device_map
from common import FileOperate


class AsysDiagnose0:
    def AmlStressDetect(self, a, b):
        return 0

    def AmlHbmDetectWithType(self, a, b, c):
        return 0

    def AmlCpuDetect(self, a, b):
        return 0

    def AmlStressRestore(self, a):
        return 0

    def halGetDeviceInfo(self, phyid, a, b, masterid):
        return 0

    def drvDeviceGetPhyIdByIndex(self, device_id, phyid):
        return 0


class AsysDiagnose1:
    def AmlStressDetect(self, a, b):
        return 1

    def AmlHbmDetectWithType(self, a, b, c):
        return 1

    def AmlCpuDetect(self, a, b):
        return 1

    def AmlStressRestore(self, a):
        return 1

    def halGetDeviceInfo(self, phyid, a, b, masterid):
        return 1

    def drvDeviceGetPhyIdByIndex(self, device_id, phyid):
        return 1


class AsysDiagnose2:
    pass


class AsysStlDiagnose0:
    def AmlAicoreStlDetect(self, a):
        return 0


class AsysStlDiagnose1:
    def AmlAicoreStlDetect(self, a):
        return 1


class Dsmi_handle:
    def dsmi_get_total_ecc_isolated_pages_info(self, dev_id, type, a):
        return 0

    def dsmi_clear_ecc_isolated_statistics_info(self, dev_id):
        return 0


class TestAsysDiagnose(AssertTest):
    def setup_method(self):
        if not os.getenv("ASCEND_OPP_PATH"):
            os.environ["ASCEND_OPP_PATH"] = "/home"
        ParamDict.clear()
        g_device_map.clear()

    def teardown_method(self):
        if os.getenv("ASCEND_OPP_PATH"):
            os.environ.pop("ASCEND_OPP_PATH")
        ParamDict.clear()
        g_device_map.clear()

    def test_diagnose_no_so(self, mocker):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "stress_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=RetCode.FAILED)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch("os.path.isfile", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)

    def test_diagnose_device_num_failed(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "stress_detect"
            d = None
            output = False
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=0)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B2 V1")
        mocker.patch("os.path.isfile", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)

    def test_diagnose_check_support_no_device_logs_error(self, mocker, caplog):
        # devices_num == 0 must log "No available device found." instead of
        # returning False silently; cpu_detect keeps _check_support past the
        # VM/opp checks so the zero-device branch is the one that fires.
        diagnose = object.__new__(AsysDiagnose)
        diagnose.finish_flag = False
        diagnose.device_obj = DeviceInfo()
        diagnose.devices_num = 0
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("os.getuid", return_value=0)
        self.assertTrue(not diagnose._check_support("cpu_detect"))
        self.assertTrue("No available device found." in caplog.text)

    def test_diagnose_virt_tool_missing_error(self, mocker, caplog):
        # A bare machine with a simplified OS (or a container without systemd)
        # has no systemd-detect-virt binary: that must be a precise error, not
        # the misleading "cannot be executed on VMs and docker".

        class Args:
            subparser_name = "diagnose"
            r = "stress_detect"
            d = 0
            output = False
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B2 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=False)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)
        self.assertTrue("The systemd-detect-virt command does not exist" in caplog.text)
        self.assertTrue(
            "The diagnose command cannot be executed on VMs and docker."
            not in caplog.text
        )

    def test_diagnose_1p(self, mocker, tmp_path):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "stress_detect"
            d = None
            output = str(tmp_path)
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B3 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        info_log = mocker.spy(asys_diagnose, "log_info")
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        ret_file = next(tmp_path.glob("diagnose_result_*.txt"))
        self.assertTrue(ret_file.is_file())
        info_log.assert_any_call(f"output file: {ret_file.resolve()}", force=True)

    def test_diagnose_hbm_1p(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "hbm_detect"
            d = None
            output = "./"
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=1)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        ret_file = [f for f in os.listdir("./") if f.startswith("diagnose_result")][0]
        self.assertTrue(os.path.isfile(ret_file))
        os.remove(ret_file)

    def test_diagnose_cpu_1p(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "cpu_detect"
            d = None
            output = "./"
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=1)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        ret_file = [f for f in os.listdir("./") if f.startswith("diagnose_result")][0]
        self.assertTrue(os.path.isfile(ret_file))
        os.remove(ret_file)

    def test_diagnose_2p(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "stress_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910B4-1 V1"
        )
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_hbm_2p(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "hbm_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=1)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_cpu_2p(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "cpu_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=1)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9393 V1"
        )
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_hbm_2p_dsmi(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "hbm_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_drvdsmi_env_type", return_value=Dsmi_handle())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9382 V1"
        )
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_hbm_2p_dsmi_lt_zero(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "hbm_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_drvdsmi_env_type", return_value=Dsmi_handle())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=-1)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9372 V1"
        )
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_hbm_2p_ecc_lt_zero(self, mocker):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = "hbm_detect"
            d = None
            output = None
            timeout = 3

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=-64)
        mocker.patch.object(DeviceInfo, "clear_ecc_isolated", return_value=-1)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9362 V1"
        )
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_d_zero(self, mocker):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "stress_detect"
            subparser_name = "diagnose"
            output = "./"
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        ret_file = [f for f in os.listdir("./") if f.startswith("diagnose_result")][0]
        self.assertTrue(os.path.isfile(ret_file))
        os.remove(ret_file)

    @pytest.mark.parametrize(
        "ascend_ml, res", [(AsysDiagnose1, True), (AsysDiagnose2, False)]
    )
    def test_diagnose_run_stress_detect(self, ascend_ml, res, mocker, caplog):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "stress_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=ascend_ml())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B2 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        if res:
            self.assertTrue(AsysDiagnose().run() is res)
        else:
            AsysDiagnose().run()
            self.assertTrue("Failed to run stress_detect" in caplog.text)

    @pytest.mark.parametrize(
        ["run_mode"], [("stress_detect",), ("hbm_detect",), ("cpu_detect",)]
    )
    def test_diagnose_uesr_error(self, mocker, run_mode):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = run_mode
            d = None
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=1000)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B3 V1")
        mocker.patch("os.path.isfile", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(not AsysDiagnose().run())

    @pytest.mark.parametrize(
        ["run_mode"], [("stress_detect",), ("hbm_detect",), ("cpu_detect",)]
    )
    def test_diagnose_soc_error(self, mocker, run_mode):
        self.assertTrue(True)

        class Args:
            subparser_name = "diagnose"
            r = run_mode
            d = None
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 9104 V1")
        mocker.patch("os.path.isfile", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(not AsysDiagnose().run())

    def test_diagnose_run_without_opp_kernel(self, mocker):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "stress_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910B4-1 V1"
        )
        mocker.patch("os.path.isfile", return_value=False)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)

    def test_diagnose_run_hbm_timeout_le_zero(self, mocker, caplog):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "hbm_detect"
            subparser_name = "diagnose"
            output = None
            timeout = -1

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)
        self.assertTrue(
            "The value of timeout must be in the range of [0, 604800] seconds, input: -1."
            in caplog.text
        )

    def test_diagnose_run_cpu_timeout_le_one(self, mocker, caplog):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "cpu_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 0

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)
        self.assertTrue(
            "The value of timeout must be in the range of [1, 604800] seconds, input: 0."
            in caplog.text
        )

    def test_diagnose_run_hbm_timeout_not_int(self, mocker):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "hbm_detect"
            subparser_name = "diagnose"
            output = None
            timeout = [-3]

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B2 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        try:
            AsysDiagnose().run()
        except TypeError as e:
            self.assertTrue(
                "'<' not supported between instances of 'list' and 'int'" in str(e)
            )
        else:
            self.assertTrue(False)

    def test_diagnose_run_cpu_timeout_not_int(self, mocker):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "cpu_detect"
            subparser_name = "diagnose"
            output = None
            timeout = {-3}

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose1())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        try:
            AsysDiagnose().run()
        except TypeError as e:
            self.assertTrue(
                "'<' not supported between instances of 'set' and 'int'" in str(e)
            )
        else:
            self.assertTrue(False)

    def test_diagnose_run_hbm_aml_api_error(self, mocker, caplog):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "hbm_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 5

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose2())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run())
        self.assertTrue(
            "Failed to run hbm detect, device_id: " in caplog.text
            and "error_msg: 'AsysDiagnose2' object has no attribute 'AmlHbmDetectWithType'"
            in caplog.text
        )

    def test_diagnose_run_cpu_aml_api_error(self, mocker, caplog):
        self.assertTrue(True)

        class Args:
            d = 0
            r = "cpu_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 5

        mocker.patch("drv.LoadSoType.get_drvhal_env_type", return_value=AsysDiagnose0())
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose2())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch("os.path.isfile", return_value=False)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run())
        self.assertTrue(
            "Failed to run cpu detect, device_id: " in caplog.text
            and "error_msg: 'AsysDiagnose2' object has no attribute 'AmlCpuDetect'"
            in caplog.text
        )

    def test_diagnose_run_hbm_without_timeout(self, caplog):
        self.assertTrue(True)

        class HbmMocker:
            def get_ecc_isolated_page(self, a):
                return 0

        from common.interface import run_hbm

        ret = [1, 2]
        device_id = 1
        device_obj = HbmMocker()
        run_hbm(device_id, device_obj, ret)
        self.assertTrue(ret == [1, ["Warn", "0"]])
        self.assertTrue(
            "Failed to run hbm detect, device_id: 1, "
            "error_msg: 'HbmMocker' object has no attribute 'ascend_ml'" in caplog.text
        )

    def test_diagnose_run_cpu_master_id_error(self):
        from common.interface import run_cpu

        self.assertTrue(run_cpu(-1, 0, {}) == {-1: "Warn"})

    def test_diagnose_run_hbm_master_id_error(self):
        from common.interface import run_hbm

        self.assertTrue(run_hbm(-1, 0, {}) == {-1: ["Warn", "0"]})

    def test_diagnose_get_devices_master_id(self, mocker):
        from common.interface import get_devices_master_id

        self.assertTrue(True)

        class HalDevice:
            @staticmethod
            def get_phyid_from_logicid(device_id):
                return RetCode.FAILED

        self.assertTrue(get_devices_master_id(HalDevice(), [0]) == {0: 0})
        self.assertTrue(get_devices_master_id(HalDevice(), [0, 1]) == {0: -1, 1: -1})

    @pytest.mark.parametrize(["device_id"], [(False,), (0,), (1,), (2,), (3,)])
    def test_diagnose_device_error_d(self, device_id, mocker, caplog, capsys):
        self.assertTrue(True)

        class Args:
            d = device_id
            r = "stress_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 5

        chip_info = "Unknown" if int(device_id) in [0, 1] else "Ascend 910B1 V1"
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch("common.interface.run_hbm", return_value={0: "Pass"})
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value=chip_info)
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())

        if device_id is False:
            self.assertTrue(not AsysDiagnose().run())
            # 芯片信息查询失败（Unknown）不能报成"芯片不支持"
            self.assertTrue(
                "Failed to get chip info of device 0, "
                "please check the device status and the driver." in caplog.text
            )
            self.assertTrue(
                "Failed to get chip info of device 3, "
                "please check the device status and the driver." in caplog.text
            )
            self.assertTrue("does not support" not in caplog.text)
        elif device_id in [0, 1]:
            self.assertTrue(not AsysDiagnose().run())
            self.assertTrue(
                f"Failed to get chip info of device {device_id}, "
                "please check the device status and the driver." in caplog.text
            )
            self.assertTrue("does not support Unknown" not in caplog.text)
        else:
            self.assertTrue(AsysDiagnose().run())
            except_msg = "| Stress Detect      | Pass                   |"
            captured = capsys.readouterr()
            self.assertTrue(except_msg in captured.out)

    @pytest.mark.parametrize(
        ["run_mode"],
        [("stress_detect",), ("cpu_detect",), ("hbm_detect",), ("component",)],
    )
    def test_diagnose_device_without_d(self, run_mode, mocker, caplog, capsys):
        self.assertTrue(True)

        class Args:
            d = False
            r = run_mode
            subparser_name = "diagnose"
            output = None
            timeout = 5

        fake_ret = subprocess.Popen(
            "ls",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        # waiting 钉为静默空操作不改变本用例断言（期望串本就不含 spinner
        # 输出）；保留它消除 wait_view 线程时序噪声与 t.join() 最长一个
        # spinner 周期（0.4s）的空等，并与 without_a3 家族打桩策略一致。
        mocker.patch("diagnose.asys_diagnose.waiting")
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        ret = (
            {2: ["Pass", "0"], 3: ["Pass", "0"]}
            if run_mode == "hbm_detect"
            else {2: "Pass", 3: "Pass"}
        )
        mocker.patch("common.interface.run_diagnose", return_value=ret)
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose.get_diagnose_devices_chip_info",
            return_value=([2, 3], "Ascend 910B1 V1"),
        )
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose._check_support", return_value=True
        )
        mocker.patch("os.getuid", return_value=0)
        mocker.patch("os.path.exists", return_value=True)

        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())

        AsysDiagnose().run()
        if run_mode == "stress_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Performance --------+-----------------------------+
 | Stress Detect          | Warn, Warn, Pass, Pass      |
 +------------------------+-----------------------------+
"""
        elif run_mode == "cpu_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Hardware -----------+-----------------------------+
 | CPU Detect             | Warn, Warn, Pass, Pass      |
 +------------------------+-----------------------------+
"""
        elif run_mode == "hbm_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Hardware -----------+-----------------------------+
 | HBM Detect             | Warn, Warn, Pass, Pass      |
 |                        | (0, 0, 0, 0)                |
 +------------------------+-----------------------------+
"""
        elif run_mode == "component":
            except_msg = """
 +------------------------+------------------------+
 | Group of 4 Device      | Diagnostic Result      |
 +========================+========================+
 +--- Component ----------+------------------------+
 | AI Vector              | Pass - All             |
 +------------------------+------------------------+
"""

        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)

    @pytest.mark.parametrize(
        ("chip_models", "master_ids", "expected_calls"),
        [
            (["Ascend 910_93 V1"] * 3, [0, 0, 2], [0, 2]),
            (["Ascend 910B1 V1"] * 3, [0, 0, 2], [0, 1, 2]),
            (
                ["Ascend 910_93 V1", "Ascend 910_93 V1", "Ascend 910B1 V1"],
                [0, 2, 2],
                [0, 1, 2],
            ),
            (
                ["Ascend 910B1 V1", "Ascend 910_93 V1", "Ascend 910_93 V1"],
                [0, 0, 2],
                [0, 1, 2],
            ),
        ],
    )
    def test_diagnose_all_devices_dispatches_by_chip_family(
        self, monkeypatch, capsys, chip_models, master_ids, expected_calls
    ):
        class Args:
            d = None
            r = "cpu_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 5

        class FakeSupportedChip:
            def get_supported_chip_info(self, device_id):
                return True, chip_models[device_id]

        calls = []
        reported_results = {}

        class FakeAscendMl:
            def AmlCpuDetect(self, device_id, _timeout):
                calls.append(device_id.value)
                return 0

        class FakeDevice:
            ascend_ml = FakeAscendMl()

            @staticmethod
            def get_phyid_from_logicid(device_id):
                return device_id

            @staticmethod
            def get_masterid_from_phyid(phy_id):
                return master_ids[phy_id]

        monkeypatch.setattr(
            asys_diagnose,
            "AsysDiagnoseSupportedChip",
            lambda: FakeSupportedChip(),
        )
        monkeypatch.setattr(asys_diagnose, "run_linux_cmd", lambda *_args, **_kw: True)
        monkeypatch.setattr(asys_diagnose, "check_command", lambda *_args: True)
        monkeypatch.setattr(asys_diagnose.os, "getuid", lambda: 0)
        monkeypatch.setattr(AsysDiagnose, "wait_view", lambda _self: None)
        monkeypatch.setattr(
            AsysDiagnose,
            "print_save",
            lambda _self, _device_id, result, _run_mode: reported_results.update(
                result
            ),
        )

        ParamDict.clear()
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        diagnose = object.__new__(AsysDiagnose)
        diagnose.finish_flag = False
        diagnose.device_obj = FakeDevice()
        diagnose.devices_num = len(chip_models)

        self.assertTrue(diagnose.hardware_detect("cpu_detect"))
        self.assertTrue(sorted(calls) == expected_calls)
        if len(set(chip_models)) > 1:
            self.assertTrue(sorted(reported_results) == [0, 1, 2])
        capsys.readouterr()

    def test_hardware_detect_empty_devices_reports_unsupported(
        self, monkeypatch, caplog
    ):
        """An empty supported-device set must retain the explicit failure log."""

        monkeypatch.setattr(
            AsysDiagnose,
            "get_diagnose_devices_chip_info",
            lambda _self, _device_id: ([], "Unknown"),
        )
        monkeypatch.setattr(ParamDict, "get_arg", lambda _self, _key: False)
        diagnose = object.__new__(AsysDiagnose)

        assert diagnose.hardware_detect("cpu_detect") is False
        assert "Unknown is not supported." in caplog.text

    @pytest.mark.parametrize(
        ["run_mode", "results", "expect_warn"],
        [
            # HBM mode stores [result, ecc_count] pairs: the warn membership
            # check must normalize the value or the aml-log hint never fires.
            ("hbm_detect", {0: ["Warn", "0"]}, True),
            ("hbm_detect", {0: ["Pass", "3"]}, False),
            ("stress_detect", {0: "Warn"}, True),
            ("stress_detect", {0: "Pass"}, False),
        ],
    )
    def test_hardware_detect_warn_hint_fires_in_hbm_mode(
        self, monkeypatch, caplog, run_mode, results, expect_warn
    ):
        """The "please analyze aml logs" hint must also fire for HBM results."""

        class FakeHandler:
            def run_diagnose(self, _device_obj, _devices, _mode):
                return dict(results)

        # stress_detect gates on opp_kernel files; the point of this test is the
        # warn membership check, so route every mode through cpu-style checks by
        # asserting on stress results via the same _check_support bypass.
        monkeypatch.setattr(AsysDiagnose, "_check_support", lambda _self, _mode: True)
        monkeypatch.setattr(
            asys_diagnose.ChipHandler, "get_handler", lambda *_args: FakeHandler()
        )
        monkeypatch.setattr(
            asys_diagnose,
            "AsysDiagnoseSupportedChip",
            lambda: type(
                "S",
                (),
                {
                    "get_supported_chip_info": staticmethod(
                        lambda i: (True, "Ascend 910B1 V1")
                    )
                },
            )(),
        )
        monkeypatch.setattr(asys_diagnose, "check_command", lambda *_args: True)
        monkeypatch.setattr(asys_diagnose, "run_linux_cmd", lambda *_args, **_kw: True)
        monkeypatch.setattr(asys_diagnose.os, "getuid", lambda: 0)
        monkeypatch.setattr(AsysDiagnose, "wait_view", lambda _self: None)
        monkeypatch.setattr(AsysDiagnose, "print_save", lambda *_args: None)
        monkeypatch.setattr(ParamDict, "get_arg", lambda _self, _key: False)

        diagnose = object.__new__(AsysDiagnose)
        diagnose.finish_flag = False
        diagnose.device_obj = DeviceInfo()
        diagnose.devices_num = 1

        assert diagnose.hardware_detect(run_mode) is True
        assert ("please analyze aml logs" in caplog.text) is expect_warn

    def test_diagnose_aicore_stl_950_pass(self, mocker, capsys):
        """aicore_stl_detect on Ascend950 with a passing device."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 950 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        except_msg = "AICore STL Detect"
        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)

    def test_diagnose_aicore_stl_950_fail(self, mocker):
        """aicore_stl_detect on Ascend950 with a failing device returns Warn but run() True."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose1()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 950 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)

    def test_diagnose_aicore_stl_not_950(self, mocker, caplog):
        """aicore_stl_detect is intercepted on unsupported chips (e.g. 910B)."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)
        self.assertTrue(
            "The aicore_stl_detect mode is only supported on Ascend350/950/960DT."
            in caplog.text
        )

    def test_diagnose_aicore_stl_960dt_pass(self, mocker, capsys):
        """aicore_stl_detect on Ascend960DT with a passing device."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 960DT V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        except_msg = "AICore STL Detect"
        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)

    def test_diagnose_aicore_stl_350_pass(self, mocker, capsys):
        """aicore_stl_detect on Ascend350 with a passing device."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 350 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        except_msg = "AICore STL Detect"
        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)

    def test_diagnose_aicore_stl_960pr_intercepted(self, mocker, caplog):
        """aicore_stl_detect is intercepted on Ascend960PR (960 family, DT only)."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 960PR V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)
        self.assertTrue(
            "The aicore_stl_detect mode is only supported on Ascend350/950/960DT."
            in caplog.text
        )

    def test_diagnose_aicore_stl_no_so(self, mocker):
        """aicore_stl_detect fails fast when libaml_aicore_stl.so is not loaded."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mocker.patch("drv.LoadSoType.get_aml_aicore_stl", return_value=RetCode.FAILED)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 950 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is False)

    def test_diagnose_aicore_stl_timeout_ignored(self, mocker, caplog):
        """--timeout is accepted but warned-and-ignored for aicore_stl_detect."""
        self.assertTrue(True)
        import logging

        caplog.set_level(logging.WARNING)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 90

        mocker.patch(
            "drv.LoadSoType.get_aml_aicore_stl", return_value=AsysStlDiagnose0()
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 950 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        warning_log = mocker.spy(asys_diagnose, "log_warning")
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        self.assertTrue(AsysDiagnose().run() is True)
        warning_msg = "The --timeout argument is not supported in aicore_stl_detect mode and will be ignored."
        self.assertTrue(warning_msg in caplog.text)
        warning_log.assert_any_call(warning_msg, force=True)

    def test_diagnose_aicore_stl_loads_so(self, mocker):
        """aicore_stl_detect loads libaml_aicore_stl.so and assigns it to device_obj.aml_aicore_stl."""
        self.assertTrue(True)

        class Args:
            d = 0
            r = "aicore_stl_detect"
            subparser_name = "diagnose"
            output = None
            timeout = None

        mock_stl = AsysStlDiagnose0()
        mocker.patch("drv.LoadSoType.get_aml_aicore_stl", return_value=mock_stl)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=1)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 950 V1")
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("diagnose.asys_diagnose.run_linux_cmd", return_value=True)
        mocker.patch("diagnose.asys_diagnose.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())
        diag = AsysDiagnose()
        result = diag.run()
        self.assertTrue(result is True)
        self.assertTrue(diag.device_obj.aml_aicore_stl is mock_stl)

    def test_diagnose_run_aicore_stl_master_id_error(self):
        from common.interface import run_aicore_stl

        self.assertTrue(run_aicore_stl(-1, 0, {}) == {-1: "Warn"})

    def test_diagnose_run_aicore_stl_no_handle(self, caplog):
        from common.interface import run_aicore_stl

        class StlMocker:
            aml_aicore_stl = None

        ret = {}
        run_aicore_stl(1, StlMocker(), ret)
        self.assertTrue(ret == {1: "Warn"})
        self.assertTrue("libaml_aicore_stl.so is not loaded" in caplog.text)

    def test_diagnose_run_aicore_stl_api_error(self, caplog):
        from common.interface import run_aicore_stl

        class StlMocker:
            aml_aicore_stl = AsysDiagnose2()  # no AmlAicoreStlDetect attribute

        ret = {}
        run_aicore_stl(0, StlMocker(), ret)
        self.assertTrue(ret == {0: "Warn"})
        self.assertTrue("Failed to run aicore_stl_detect" in caplog.text)

    def test_diagnose_env_detect_device_zero(self, mocker, caplog, capsys):
        fake_ret = subprocess.Popen(
            "ls",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch.object(ParamDict, "get_arg", return_value=0)
        diagnose = AsysDiagnose()
        self.assertTrue(diagnose.env_detect("component"))

    def test_run_msaicerr_cmd_oserror_marks_device_failed(self, mocker, caplog):
        # #955 改用 run_timed（进程组超时），mock 也须落在该层
        mocker.patch(
            "diagnose.asys_diagnose.run_timed",
            side_effect=FileNotFoundError("msaicerr unavailable"),
        )
        result = {}

        output = AsysDiagnose.run_msaicerr_cmd("/missing/msaicerr.py", 3, result)

        self.assertTrue(output == "")
        self.assertTrue(result == {3: "Fail"})
        self.assertTrue("Run command:" in caplog.text)
        self.assertTrue("msaicerr unavailable" in caplog.text)

    @pytest.mark.parametrize(
        ["device_id", "return_codes", "expected_result", "debug_writable"],
        [
            (False, (0, 0), True, True),
            (False, (1, 0), False, True),
            (False, (1, 1), False, True),
            (0, (1, 0), False, True),
            (False, (1, 0), False, False),
        ],
    )
    def test_diagnose_env_detect_preserves_per_device_output(
        self,
        monkeypatch,
        tmp_path,
        capsys,
        device_id,
        return_codes,
        expected_result,
        debug_writable,
    ):
        project_path = tmp_path / "project"
        msaicerr_path = project_path / "msaicerr" / "msaicerr.py"
        msaicerr_path.parent.mkdir(parents=True)
        msaicerr_path.write_text(
            "import sys\n"
            "device_id = int(sys.argv[-1].split('=')[1])\n"
            "print(f'device {device_id} diagnostic details')\n"
            "print(f'device {device_id} stderr details', file=sys.stderr)\n"
            f"sys.exit({return_codes!r}[device_id])\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(DeviceInfo, "get_device_count", lambda _self: 2)

        def get_arg(_self, key, _default=False):
            return device_id if key == "device_id" else False

        monkeypatch.setattr(ParamDict, "get_arg", get_arg)
        monkeypatch.setattr(FileOperate, "check_access", lambda *_args: debug_writable)
        monkeypatch.setattr(
            ParamDict,
            "tools_path",
            property(lambda _self: project_path / "src" / "asys"),
        )

        diagnose = AsysDiagnose()
        self.assertTrue(diagnose.env_detect("component") is expected_result)
        output = capsys.readouterr().out
        if device_id is False:
            failed_devices = {
                i for i, return_code in enumerate(return_codes) if return_code
            }
        elif return_codes[device_id]:
            failed_devices = {device_id}
        else:
            failed_devices = set()
        for current_device_id in range(2):
            should_print = current_device_id in failed_devices
            details = f"device {current_device_id} diagnostic details"
            stderr_details = f"device {current_device_id} stderr details"
            device_label = f"Device ID: {current_device_id}"
            self.assertTrue((details in output) is should_print)
            self.assertTrue((stderr_details in output) is should_print)
            expected_label_count = int(should_print and device_id is False)
            if device_id is not False and device_id == current_device_id:
                expected_label_count = 1
            self.assertTrue(output.count(device_label) == expected_label_count)

    def test_diagnose_env_detect_not_have_msaicerr(self, mocker, caplog, capsys):
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch.object(ParamDict, "get_arg", return_value=0)
        mocker.patch("os.path.exists", return_value=False)
        diagnose = AsysDiagnose()
        self.assertTrue(not diagnose.env_detect("component"))

    def test_diagnose_env_detect_not_have_w_permission(self, mocker, caplog, capsys):
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch.object(ParamDict, "get_arg", return_value=False)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.object(FileOperate, "check_access", return_value=False)
        mocker.patch.object(Path, "exists", return_value=True)
        open_log = mocker.patch.object(asys_diagnose, "open_log", create=True)
        close_log = mocker.patch.object(asys_diagnose, "close_log", create=True)
        diagnose = AsysDiagnose()
        self.assertTrue(not diagnose.env_detect("component"))
        self.assertTrue(
            f"The current directory {os.getcwd()} is not writable. Please check."
            in caplog.text
        )
        # 目录不可写时不再把可能不存在的 debug_info.txt 也写成不可写
        self.assertTrue("debug_info.txt" not in caplog.text)
        open_log.assert_not_called()
        close_log.assert_not_called()

    def test_diagnose_env_detect_debug_info_not_writable(self, mocker, caplog, capsys):
        # The directory is writable but debug_info.txt is not: only the file is
        # reported, with its path.
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch.object(ParamDict, "get_arg", return_value=False)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch(
            "common.FileOperate.check_access",
            side_effect=lambda path, _mode: not str(path).endswith("debug_info.txt"),
        )
        mocker.patch.object(Path, "exists", return_value=True)
        open_log = mocker.patch.object(asys_diagnose, "open_log", create=True)
        close_log = mocker.patch.object(asys_diagnose, "close_log", create=True)
        diagnose = AsysDiagnose()
        self.assertTrue(not diagnose.env_detect("component"))
        self.assertTrue(
            f"The file {Path(os.getcwd(), 'debug_info.txt')} is not writable. "
            "Please check." in caplog.text
        )
        self.assertTrue("The current directory" not in caplog.text)
        open_log.assert_not_called()
        close_log.assert_not_called()

    def test_diagnose_env_detect_device_eq_zero(self, mocker, caplog, capsys):
        fake_ret = subprocess.Popen(
            "ls",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=0)
        mocker.patch.object(ParamDict, "get_arg", return_value=False)
        diagnose = AsysDiagnose()
        self.assertTrue(not diagnose.env_detect("component"))

    def test_diagnose_env_detect(self, mocker):
        fake_ret = subprocess.Popen(
            "lsas",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch.object(ParamDict, "get_arg", return_value=False)
        mocker.patch.object(Path, "exists", return_value=False)
        diagnose = AsysDiagnose()
        self.assertTrue(not diagnose.env_detect("component"))

    @pytest.mark.parametrize(
        ["run_mode"],
        [("stress_detect",), ("cpu_detect",), ("hbm_detect",), ("component",)],
    )
    def test_diagnose_device_without_a3(self, run_mode, mocker, caplog, capsys):
        self.assertTrue(True)

        class Args:
            d = False
            r = run_mode
            subparser_name = "diagnose"
            output = None
            timeout = 5

        fake_ret = subprocess.Popen(
            "ls",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        # #469：spinner 是线程调度时序噪声（周期数随宿主负载/GIL 竞争漂移），
        # 期望串不再携带 spinner 输出，waiting 钉为静默空操作。
        mocker.patch("diagnose.asys_diagnose.waiting")
        # 910_93 hbm_detect/cpu_detect bypass the mocked interface.run_diagnose
        # and call run_hbm/run_cpu: mock the dsmi/hal queries they touch so the
        # ECC stats are environment-independent (same mocks as the hbm cases).
        # side_effect [0, 4]: ecc grows 4 per device, distinguishable from the
        # hardcoded "0" placeholder of undiagnosed devices 0/1.
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", side_effect=[0, 4])
        mocker.patch.object(DeviceInfo, "get_phyid_from_logicid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_masterid_from_phyid", return_value=0)
        ret = (
            {2: ["Pass", "0"], 3: ["Pass", "0"]}
            if run_mode == "hbm_detect"
            else {2: "Pass", 3: "Pass"}
        )
        mocker.patch("common.interface.run_diagnose", return_value=ret)
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose.get_diagnose_devices_chip_info",
            return_value=([2, 3], "Ascend 910_93"),
        )
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose._check_support", return_value=True
        )
        mocker.patch("os.getuid", return_value=0)
        mocker.patch("os.path.exists", return_value=True)

        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())

        AsysDiagnose().run()
        if run_mode == "stress_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Performance --------+-----------------------------+
 | Stress Detect          | Warn, Warn, Pass, Pass      |
 +------------------------+-----------------------------+
"""
        elif run_mode == "cpu_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Hardware -----------+-----------------------------+
 | CPU Detect             | Warn, Warn, Pass, Pass      |
 +------------------------+-----------------------------+
"""
        elif run_mode == "hbm_detect":
            except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Hardware -----------+-----------------------------+
 | HBM Detect             | Warn, Warn, Pass, Pass      |
 |                        | (0, 0, 4, 4)                |
 +------------------------+-----------------------------+
"""
        elif run_mode == "component":
            except_msg = """
 +------------------------+------------------------+
 | Group of 4 Device      | Diagnostic Result      |
 +========================+========================+
 +--- Component ----------+------------------------+
 | AI Vector              | Pass - All             |
 +------------------------+------------------------+
"""
        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)

    def test_diagnose_device_without_a3_ecc_unqueryable(self, mocker, caplog, capsys):
        """hbm_detect with unqueryable ECC stats: pins the "-" branch of run_hbm.

        Same setup as test_diagnose_device_without_a3, but get_ecc_isolated_page
        returns "-" (dsmi handle absent), so the ECC count column is "-" too and
        the "cannot be queried" warning fires. Keeps that user-visible branch
        covered no matter whether the host has a real NPU driver.
        """

        class Args:
            d = False
            r = "hbm_detect"
            subparser_name = "diagnose"
            output = None
            timeout = 5

        fake_ret = subprocess.Popen(
            "ls",
            shell=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
        )  # nosec B602  # test mock creation
        mocker.patch("subprocess.Popen", return_value=fake_ret)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysDiagnose0())
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=4)
        mocker.patch("diagnose.asys_diagnose.waiting")
        mocker.patch.object(DeviceInfo, "get_ecc_isolated_page", return_value="-")
        mocker.patch.object(DeviceInfo, "get_phyid_from_logicid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_masterid_from_phyid", return_value=0)
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose.get_diagnose_devices_chip_info",
            return_value=([2, 3], "Ascend 910_93"),
        )
        mocker.patch(
            "diagnose.asys_diagnose.AsysDiagnose._check_support", return_value=True
        )
        mocker.patch("os.getuid", return_value=0)
        mocker.patch("os.path.exists", return_value=True)

        ParamDict().set_env_type("EP")
        ParamDict().set_args(Args())

        AsysDiagnose().run()
        except_msg = """
 +------------------------+-----------------------------+
 | Group of 4 Device      | Diagnostic Result           |
 +========================+=============================+
 +--- Hardware -----------+-----------------------------+
 | HBM Detect             | Warn, Warn, Pass, Pass      |
 |                        | (0, 0, -, -)                |
 +------------------------+-----------------------------+
"""
        captured = capsys.readouterr()
        self.assertTrue(except_msg in captured.out)
        self.assertTrue(
            "The statistics of all uncorrectable ECC errors in the lifecycle "
            "cannot be queried." in caplog.text
        )
