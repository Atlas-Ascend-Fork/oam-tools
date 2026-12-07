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

# ruff: noqa: E501  # long lines in the stub table

"""Shared status-query stubs for the info status-table UT.

#469：get_status_info 的表格断言必须与执行环境解耦——真实 NPU 宿主上未
mock 的 dsmi/hal 查询返回真实值，且真实芯片名会激活 config_table 的按芯
片行过滤（ddr_* 行对含 910B\\d / 910_93 / 950 / 960 / 350 的芯片名整体
不渲染），状态表内容随宿主漂移。以下桩值把全部状态查询钉死，任何环境
输出一致；数值与各测试文件 DeviceInfoMock 场景保持同源。

test_info.py 与 test_info_ascend91095.py 的 test_info_status 五变体逐字
节同源，共用本模块避免两份漂移。
"""

from common.device import DeviceInfo

STATUS_QUERY_STUBS = {
    "get_chip_info": "Ascend 910B4 V1",
    "get_device_power": 875,
    "get_device_temperature": 56,
    "get_device_health": "Healthy",
    "get_device_cpu_info": [6, 1, 930, 2000],
    "get_device_aic_info": [20, 900, 800],
    "get_device_bus_info": [930, 2700, 2000, 2000, 2300],
    "get_device_memory_info": [1024, 512],
    "get_device_hbm_info": [32768, 2658, 0, 0],
    "get_device_utilization_rate": 0,
    "get_device_frequency": 2600,
    "get_device_hbm_volt_freq": [1200, 1600],
}


def pin_status_queries(mocker, skip=()):
    """Pin every DeviceInfo status query in STATUS_QUERY_STUBS.

    ``skip`` names queries to leave real (e.g. memory/hbm scenarios that mock
    the dsmi handle themselves); skipped names must be mocked by the caller.
    """
    for name, value in STATUS_QUERY_STUBS.items():
        if name not in skip:
            mocker.patch.object(DeviceInfo, name, return_value=value)
