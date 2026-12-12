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

from argparse import Namespace


from config_cmd import AsysConfig
from params import ParamDict
from ..conftest import AssertTest
from common.device import DeviceInfo
from common.chip_handler import g_device_map


class AsysConfig0:
    def AmlStressRestore(self, *_args):
        return 0


class AsysConfig1:
    def AmlStressRestore(self, *_args):
        return 1


class AsysConfigOSError:
    def AmlStressRestore(self, *_args):
        raise OSError("mock aml stress restore failure")


class TestAsysConfig(AssertTest):
    def setup_method(self):
        ParamDict.clear()
        g_device_map.clear()

    def teardown_method(self):
        ParamDict.clear()

    def test_asys_config_get_mode(self, mocker, capsys):
        args = Namespace(
            d=1, get=True, restore=False, stress_detect=True, subparser_name="config"
        )

        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch.object(DeviceInfo, "get_device_aic_info", return_value=[0, 850, 0])
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, 0, 0, 0, 0]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run())
        captured = capsys.readouterr()
        expect_ret = """
 +---------------------------+----------------------------+
 | Device ID: 1              | CURRENT CONFIGURATION      |
 +===========================+============================+
 | AI Core Voltage (MV)      | 850                        |
 | Bus Voltage (MV)          | 900                        |
 +---------------------------+----------------------------+
"""
        self.assertTrue(captured.out == expect_ret)

    def test_asys_config_get_mode_without_d(self, mocker, capsys):
        args = Namespace(
            d=None, get=True, restore=False, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B2 V1")
        mocker.patch.object(DeviceInfo, "get_device_aic_info", return_value=[0, 850, 0])
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, 0, 0, 0, 0]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run())
        captured = capsys.readouterr()
        expect_ret = """
 +---------------------------+----------------------------+
 | Device ID: 0              | CURRENT CONFIGURATION      |
 +===========================+============================+
 | AI Core Voltage (MV)      | 850                        |
 | Bus Voltage (MV)          | 900                        |
 +---------------------------+----------------------------+
"""
        self.assertTrue(captured.out == expect_ret)

    def test_asys_config_get_mode_without_option_error(self, mocker, caplog):
        args = Namespace(
            d=None,
            get=True,
            restore=False,
            stress_detect=False,
            subparser_name="config",
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B3 V1")
        mocker.patch.object(DeviceInfo, "get_device_aic_info", return_value=[0, 850, 0])
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, 0, 0, 0, 0]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            """At least one configuration option is required.""" in caplog.text
        )

    def test_asys_config_get_mode_without_mode_error(self, mocker, caplog):
        args = Namespace(
            d=None,
            get=False,
            restore=False,
            stress_detect=True,
            subparser_name="config",
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B4 V1")
        mocker.patch.object(DeviceInfo, "get_device_aic_info", return_value=[0, 850, 0])
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, 0, 0, 0, 0]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            "The config command requires either the --get or --restore argument"
            in caplog.text
        )

    def test_asys_config_get_mode_volt_error(self, mocker, caplog):
        args = Namespace(
            d=1, get=True, restore=False, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9391 V1"
        )
        mocker.patch.object(
            DeviceInfo, "get_device_aic_info", return_value=["-", "-", "-"]
        )
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=["-", "-", "-", "-", "-"]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue("Failed to get configuration on device 1," in caplog.text)
        # 失败原因要可见：两项查询结果，以及芯片是否支持对应配置项
        self.assertTrue("aic_info:" in caplog.text)
        self.assertTrue("bus_info:" in caplog.text)
        self.assertTrue("aic_supported:" in caplog.text)
        self.assertTrue("bus_supported:" in caplog.text)

    def test_asys_config_get_mode_aic_volt_error(self, mocker, capsys):
        args = Namespace(
            d=1, get=True, restore=False, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9381 V1"
        )
        mocker.patch.object(
            DeviceInfo, "get_device_aic_info", return_value=["-", 850, "-"]
        )
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=["-", "-", "-", "-", "-"]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run())
        captured = capsys.readouterr()
        expect_ret = """
 +---------------------------+----------------------------+
 | Device ID: 1              | CURRENT CONFIGURATION      |
 +===========================+============================+
 | AI Core Voltage (MV)      | 850                        |
 +---------------------------+----------------------------+
"""
        self.assertTrue(captured.out == expect_ret)

    def test_asys_config_get_mode_bus_volt_error(self, mocker, capsys):
        args = Namespace(
            d=1, get=True, restore=False, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9392 V1"
        )
        mocker.patch.object(
            DeviceInfo, "get_device_aic_info", return_value=["-", "-", "-"]
        )
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, "-", "-", "-", "-"]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run())
        captured = capsys.readouterr()
        expect_ret = """
 +-----------------------+----------------------------+
 | Device ID: 1          | CURRENT CONFIGURATION      |
 +=======================+============================+
 | Bus Voltage (MV)      | 900                        |
 +-----------------------+----------------------------+
"""
        self.assertTrue(captured.out == expect_ret)

    def test_asys_config_restore_mode(self, mocker):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig0())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9382 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run())

    def test_asys_config_restore_mode_chip_info_unavailable(self, mocker, caplog):
        # A failed chip info query (Unknown) or an unreadable supported chip
        # list (None) must not be reported as "the chip does not support it".
        for chip_info in (None, "Unknown"):
            caplog.clear()
            args = Namespace(
                d=1,
                get=False,
                restore=True,
                stress_detect=True,
                subparser_name="config",
            )
            mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
            mocker.patch("config_cmd.asys_config.check_command", return_value=True)
            mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig0())
            mocker.patch("os.getuid", return_value=0)
            mocker.patch(
                "config_cmd.asys_config.AsysConfigSupportedChip.get_supported_chip_info",
                return_value=(True, "Ascend 910_9382 V1"),
            )
            mocker.patch(
                "config_cmd.interface._check_supported_chips",
                return_value=(False, False, chip_info),
            )
            mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
            ParamDict().set_env_type("EP")
            ParamDict().set_args(args)

            self.assertTrue(AsysConfig().run() is False)

            self.assertTrue(
                "Failed to restore configuration on device 1: "
                "cannot obtain the chip info or read the supported chip list."
                in caplog.text
            )
            self.assertTrue("is not supported on" not in caplog.text)

    def test_asys_config_restore_mode_error(self, mocker, caplog):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9372 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            "Failed to restore configuration on device 1, ret_code: 1." in caplog.text
        )

    def test_asys_config_restore_mode_exception_logged(self, mocker, caplog):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfigOSError())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9372 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue("OSError" in caplog.text)
        self.assertTrue("mock aml stress restore failure" in caplog.text)
        self.assertTrue(
            "Failed to restore configuration on device 1, ret_code: None."
            in caplog.text
        )

    def test_asys_config_user_error(self, mocker, caplog):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=1000)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9362 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            "The config --restore command must be executed as the root user."
            in caplog.text
        )

    def test_asys_config_get_mode_as_normal_user(self, mocker, capsys, caplog):
        """The get mode is a read-only query and must not require the root user."""
        args = Namespace(
            d=1, get=True, restore=False, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("os.getuid", return_value=1000)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910B1 V1")
        mocker.patch.object(DeviceInfo, "get_device_aic_info", return_value=[0, 850, 0])
        mocker.patch.object(
            DeviceInfo, "get_device_bus_info", return_value=[900, 0, 0, 0, 0]
        )
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is True)
        self.assertTrue(
            "The config --restore command must be executed as the root user."
            not in caplog.text
        )
        captured = capsys.readouterr()
        expect_ret = """
 +---------------------------+----------------------------+
 | Device ID: 1              | CURRENT CONFIGURATION      |
 +===========================+============================+
 | AI Core Voltage (MV)      | 850                        |
 | Bus Voltage (MV)          | 900                        |
 +---------------------------+----------------------------+
"""
        self.assertTrue(captured.out == expect_ret)

    def test_asys_config_chip_error(self, mocker, caplog):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(DeviceInfo, "get_chip_info", return_value="Ascend 910 V1")
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            "The config command does not support Ascend 910 V1" in caplog.text
        )

    def test_asys_config_vm_docker_error(self, mocker, caplog):
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9361 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=False)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue(
            "The config command cannot be executed on VMs and docker, "
            "or the systemd-detect-virt probe failed or timed out." in caplog.text
        )

    def test_asys_config_virt_tool_missing_error(self, mocker, caplog):
        # A bare machine with a simplified OS (or a container without systemd)
        # has no systemd-detect-virt binary: that must be a precise error, not
        # the misleading "cannot be executed on VMs and docker".
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9361 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=2)
        mocker.patch("config_cmd.asys_config.check_command", return_value=False)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue("The systemd-detect-virt command does not exist" in caplog.text)
        self.assertTrue(
            "The config command cannot be executed on VMs and docker."
            not in caplog.text
        )

    def test_asys_config_no_device_error(self, mocker, caplog):
        # devices_num == 0 used to return False silently while an out-of-range
        # device_id got a precise message; the zero-device machine needs its
        # own hint too.
        args = Namespace(
            d=1, get=False, restore=True, stress_detect=True, subparser_name="config"
        )
        mocker.patch("drv.LoadSoType.get_ascend_ml", return_value=AsysConfig1())
        mocker.patch("os.getuid", return_value=0)
        mocker.patch.object(
            DeviceInfo, "get_chip_info", return_value="Ascend 910_9361 V1"
        )
        mocker.patch.object(DeviceInfo, "get_device_count", return_value=0)
        mocker.patch("config_cmd.asys_config.run_linux_cmd", return_value=True)
        mocker.patch("config_cmd.asys_config.check_command", return_value=True)
        ParamDict().set_env_type("EP")
        ParamDict().set_args(args)
        self.assertTrue(AsysConfig().run() is False)
        self.assertTrue("No available device found." in caplog.text)
