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

import os
import csv
import re
import sys

from common import run_command
from common import get_project_conf, get_ascend_home
from common import get_device
from common import FileOperate as f
from common import timeout_decorator
from common import log_error, log_warning
from common.const import (
    UNKNOWN,
    NONE,
    CMD_TIMEOUT,
    MEMORY_FREQUENCY,
    HBM_FREQUENCY,
    CONTROL_CPU_FREQUENCY,
    CannPkg,
)
from common.const import (
    AI_CORE_USE,
    AI_CPU_USE,
    CONTROL_CPU_USE,
    MEM_BANDWIDTH_USE,
    NOT_SUPPORT,
    MAX_CHAR_LINE,
)
from common.const import (
    ConfigOperateType,
    ConfigOptionName,
    ALL_NOT_SUPPORTED_CHIP_TYPE,
    ALL_SUPPORTED_CHIP_TYPE,
)
from common.const import GET_DEVICES_INFO_TIMEOUT
from params import ParamDict
from view import generate_report

CPU_TABLE_TITLE = " CPU Information "
AIC_TABLE_TITLE = " AI Core Information "
BUS_TABLE_TITLE = " Bus Information "
MEM_TABLE_TITLE = " Memory Information "

HOST_VERSION = " Host Version "
DEVICE_VERSION = " Device Version "

PCIE_INFO = " PCIe Info "

LSPCI_GREP_VERSION = "lspci | grep -E 'd100|d500|d801|d802|d803|d806'"
GET_COUNT = "wc -l"


class AsysInfo:
    def __init__(self):
        self.device_info = get_device()
        self.device_num = self.device_info.get_device_count()
        self.output_root_path = ParamDict().asys_output_timestamp_dir
        self.config_table = f().read_config()
        self._chip_info = ""

    @staticmethod
    def __get_pcie_info(table_data):
        pcie_info_query_cmds = {
            "PCIe Dev Count": f"{LSPCI_GREP_VERSION} | {GET_COUNT}",
            "PCIe Dev Count(normal)": f"{LSPCI_GREP_VERSION} | {GET_COUNT}",
            "PCIe Dev Count(abnormal)": f"{LSPCI_GREP_VERSION} | grep 'rev ff' | {GET_COUNT}",
        }
        for query_name, query_cmds in pcie_info_query_cmds.items():
            count = run_command(query_cmds, timeout=CMD_TIMEOUT)
            if query_name == "PCIe Dev Count" and count == "0":
                # No PCIe device at all: the whole section is meaningless.
                table_data[PCIE_INFO] = []
                break
            if not count.isdigit():
                # A failed probe is not a zero count: keep the rows that did
                # answer instead of dropping the whole section (#345).
                continue
            table_data[PCIE_INFO].append([query_name, count])
        # Decide by which probes answered, not by row count: (normal) and the
        # total run the same lspci, so the raw (normal) row carries no extra
        # information and is only shown once it is replaced by total -
        # abnormal. Showing the raw count would assert every device is
        # normal while rev ff was never counted.
        counts = dict(table_data[PCIE_INFO])
        total = counts.get("PCIe Dev Count")
        abnormal = counts.get("PCIe Dev Count(abnormal)")
        rows = []
        if total is not None:
            rows.append(["PCIe Dev Count", total])
        if total is not None and abnormal is not None:
            rows.append(["PCIe Dev Count(normal)", int(total) - int(abnormal)])
        if abnormal is not None:
            rows.append(["PCIe Dev Count(abnormal)", abnormal])
        if rows:
            table_data[PCIE_INFO] = rows
        else:
            del table_data[PCIE_INFO]

    @staticmethod
    def __get_host_info(table_data):
        host_info_query_cmds = {
            "Cpu Info": "lscpu | grep -oP '^\\s*(BIOS Model name|Model name):\\s+\\K.*' | grep -v '^-$' | head -n1",
            "Cpu Physical Count": "lscpu | grep 'Socket(s):' | cut -f2 -d: | uniq",  # arm cpuinfo no 'physical id'
            "Cpu Logical Count": "cat /proc/cpuinfo| grep 'processor' | wc -l",
            "Memory Total Size": "cat /proc/meminfo | sed -n '1p' | awk 'NR=2{print $2, $3}'",
            "Disk Total Size": """df -k / |sed -n '2p' | awk '{printf $2; print " kB"}'""",
        }
        for query_name, query_cmds in host_info_query_cmds.items():
            host_info = run_command(query_cmds, timeout=CMD_TIMEOUT)
            if not host_info:
                continue
            table_data[" Host Info "].append([query_name, host_info])

    def __get_device_count_summary(self, count_func):
        if self.device_num == 0:
            return "0 (no devices)"

        counts = [count_func(device_id) for device_id in range(self.device_num)]
        if any(type(count) is not int or count < 0 for count in counts):
            return NOT_SUPPORT

        if len(set(counts)) == 1:
            detail = f"{counts[0]} * {self.device_num}"
        else:
            detail = " + ".join(str(count) for count in counts)
        return f"{sum(counts)} ({detail})"

    def __get_device_info(self, table_data):
        device_info_query_cmds = {
            "NPU Count": self.device_num,
            "Chip Info": self.device_info.get_device_info_loop(
                self.device_num, self.device_info.get_chip_info, UNKNOWN
            ),
            "Arch Info": self.device_info.get_device_info_loop(
                self.device_num, self.device_info.get_npu_arch, UNKNOWN
            ),
            "Control CPU Count": self.__get_device_count_summary(
                self.device_info.get_ccpu_count
            ),
            "AI CPU Count": self.__get_device_count_summary(
                self.device_info.get_aicpu_count
            ),
            "AI Core Count": self.__get_device_count_summary(
                self.device_info.get_aicore_count
            ),
            "AI Vector Count": self.__get_device_count_summary(
                self.device_info.get_veccore_count
            ),
        }
        for query_name, query_cmds in device_info_query_cmds.items():
            table_data[" Device Info "].append([query_name, query_cmds])

    def get_hardware_info(self, write_file=False):
        """
        return hardware info report
        """
        table_data = {" Host Info ": [], " Device Info ": [], PCIE_INFO: []}
        # Host Info
        self.__get_host_info(table_data)
        # Device Info
        self.__get_device_info(table_data)
        # PCIe Info
        self.__get_pcie_info(table_data)
        table_header = [[f"Group of {self.device_num} Device", "INFORMATION"]]
        table_string = generate_report(table_header, table_data)
        if write_file:
            hardware_file = os.path.join(self.output_root_path, "hardware_info.txt")
            f.write_file(hardware_file, table_string)
        else:
            sys.stdout.write(table_string)

    @staticmethod
    def __software_set_env(table_data):
        env_info = []
        envs = os.environ
        for env_name, env_value in envs.items():
            if env_name == "LS_COLORS" or env_value == "":
                continue
            if len(env_value) > MAX_CHAR_LINE:
                env_info.append([env_name, env_value[:MAX_CHAR_LINE]])
                for i in range(MAX_CHAR_LINE, len(env_value), MAX_CHAR_LINE):
                    env_info.append(["", env_value[i : i + MAX_CHAR_LINE]])
            else:
                env_info.append([env_name, env_value])
        if env_info:
            table_data[" Env Information "] = env_info

    @staticmethod
    def __software_set_dep(table_data):
        dependent_packet = []
        dep_file_path = os.path.join(get_project_conf(), "dependent_package.csv")
        try:
            dep_info = f.read_file(dep_file_path)
        except (OSError, csv.Error, IndexError, UnicodeDecodeError) as e:
            # Same tolerance as read_config: one unreadable csv must not
            # take the software report and the collect chain down.
            log_warning(f"Failed to read {dep_file_path}: {e}, skip it.")
            return
        for item in dep_info:
            # Same predicate as ParamDict.set_deps, so both readers of
            # dependent_package.csv agree on what a usable row is.
            if not f.is_dep_row(item):
                log_warning(f"Skip unusable dependency row: {item}")
                continue
            info = run_command(item[1], timeout=CMD_TIMEOUT)
            if info == "NONE":
                continue
            dependent_packet.append([item[0], info])
        if dependent_packet:
            table_data[" Dependent Packet "] = dependent_packet

    def __check_support_read_option(self, option):
        if option not in self.config_table or self._chip_info == UNKNOWN:
            return True
        supported_chips = self.config_table[option][ConfigOperateType.GET.value]
        if ALL_NOT_SUPPORTED_CHIP_TYPE in supported_chips:
            return False
        if ALL_SUPPORTED_CHIP_TYPE in supported_chips or any(
            re.search(rf"{i}", self._chip_info) for i in supported_chips
        ):
            return True
        return False

    def __table_data_append(self, table, value, option):
        if value[1] != NOT_SUPPORT and self.__check_support_read_option(option):
            table.append(value)

    @staticmethod
    def __software_set_pkg(table_data):
        grep_version = "| grep Version | awk -v FS='=' '{print $2}'"
        if ParamDict().get_env_type() == "EP":
            install_path = get_ascend_home()
            for pag_name in CannPkg.get_all_pkg_list():
                if pag_name in [CannPkg.firmware, CannPkg.driver]:
                    version = run_command(
                        "cat {}/{}/version.info {}".format(
                            install_path, pag_name, grep_version
                        ),
                        timeout=CMD_TIMEOUT,
                    )
                else:
                    version = run_command(
                        "cat {}/cann/share/info/{}/version.info {}".format(
                            install_path, pag_name, grep_version
                        ),
                        timeout=CMD_TIMEOUT,
                    )
                if version == "":
                    version = "None"
                table_data[DEVICE_VERSION].append([pag_name, version])
        else:
            driver_version = run_command(
                f"cat /var/davinci/driver/version.info {grep_version}",
                timeout=CMD_TIMEOUT,
            )
            table_data[DEVICE_VERSION].append([CannPkg.driver, driver_version])
            firmware_version = run_command(
                f"cat /fw/version.info {grep_version}", timeout=CMD_TIMEOUT
            )
            table_data[DEVICE_VERSION].append([CannPkg.firmware, firmware_version])
            runtime_version = run_command(
                f"cat /usr/local/Ascend/latest/runtime/version.info {grep_version}",
                timeout=CMD_TIMEOUT,
            )
            if not runtime_version or runtime_version == "NONE":
                runtime_version = run_command(
                    f"cat /usr/local/Ascend/runtime/version.info {grep_version}",
                    timeout=CMD_TIMEOUT,
                )
            table_data[DEVICE_VERSION].append(["runtime", runtime_version])

    def get_software_info(self, write_file=False):
        """
        return software info report
        """
        table_data = {HOST_VERSION: [], DEVICE_VERSION: []}
        os_version_path = os.sep + "etc/*release"
        table_data[HOST_VERSION].append(
            ["Kernel", run_command("uname -r", timeout=CMD_TIMEOUT)]
        )
        os_version = run_command(
            "cat "
            + os_version_path
            + """ | grep PRETTY_NAME | awk -v FS='"' '{print $2}'""",
            timeout=CMD_TIMEOUT,
        )
        table_data[HOST_VERSION].append(["OS", os_version])

        self.__software_set_pkg(table_data)
        table_header = [[f"Group of {self.device_num} Device", "INFORMATION"]]
        if write_file:
            self.__software_set_dep(table_data)
            self.__software_set_env(table_data)
            table_string = generate_report(table_header, table_data)
            software_file = os.path.join(self.output_root_path, "software_info.txt")
            f.write_file(software_file, table_string)
        else:
            table_string = generate_report(table_header, table_data)
            sys.stdout.write(table_string)

    def __add_status_cpu_info(self, table_data, device_id):
        cpu_info = self.device_info.get_device_cpu_info(device_id)
        if NOT_SUPPORT in cpu_info:
            ai_cpu_c = self.device_info.get_aicpu_count(device_id)
            c_cpu_c = self.device_info.get_ccpu_count(device_id)
            c_cpu_v = NOT_SUPPORT
            c_cpu_f = self.device_info.get_device_frequency(
                device_id, CONTROL_CPU_FREQUENCY
            )
        else:
            ai_cpu_c, c_cpu_c, c_cpu_v, c_cpu_f = cpu_info

        cpu_info_list = []
        self.__table_data_append(
            cpu_info_list, ["AI CPU Count", ai_cpu_c], ConfigOptionName.ACPU_CNT.value
        )
        self.__table_data_append(
            cpu_info_list,
            [
                "AI CPU Usage (%)",
                self.device_info.get_device_utilization_rate(device_id, AI_CPU_USE),
            ],
            ConfigOptionName.ACPU_USAGE.value,
        )
        self.__table_data_append(
            cpu_info_list,
            ["Control CPU Count", c_cpu_c],
            ConfigOptionName.CCPU_CNT.value,
        )
        self.__table_data_append(
            cpu_info_list,
            [
                "Control CPU Usage (%)",
                self.device_info.get_device_utilization_rate(
                    device_id, CONTROL_CPU_USE
                ),
            ],
            ConfigOptionName.CCPU_USAGE.value,
        )
        self.__table_data_append(
            cpu_info_list,
            ["Control CPU Frequency (MHZ)", c_cpu_f],
            ConfigOptionName.CCPU_FREQUENCY.value,
        )
        self.__table_data_append(
            cpu_info_list,
            ["Control CPU Voltage (MV)", c_cpu_v],
            ConfigOptionName.CCPU_VOLTAGE.value,
        )
        if cpu_info_list:
            table_data[CPU_TABLE_TITLE] = cpu_info_list
        else:
            table_data.pop(CPU_TABLE_TITLE)

    def __add_status_aic_info(self, table_data, device_id):
        accuracy_device = get_device(device_id)
        aic_info = accuracy_device.get_device_aic_info(device_id)
        if any(i in aic_info for i in accuracy_device.UNSUPPORTED_KEY_WORDS):
            aic_c = self.device_info.get_aicore_count(device_id)
            aic_v = accuracy_device.get_device_voltage(device_id)
            aic_f = accuracy_device.get_device_aicore_frequency(device_id)
        else:
            aic_c, aic_v, aic_f = aic_info
        aic_info_list = []
        self.__table_data_append(
            aic_info_list, ["AI Core Count", aic_c], ConfigOptionName.AIC_CNT.value
        )
        self.__table_data_append(
            aic_info_list,
            [
                "AI Core Usage (%)",
                self.device_info.get_device_utilization_rate(device_id, AI_CORE_USE),
            ],
            ConfigOptionName.AIC_USAGE.value,
        )
        self.__table_data_append(
            aic_info_list,
            ["AI Core Frequency (MHZ)", aic_f],
            ConfigOptionName.AIC_FREQUENCY.value,
        )
        self.__table_data_append(
            aic_info_list,
            ["AI Core Voltage (MV)", aic_v],
            ConfigOptionName.AIC_VOLTAGE.value,
        )
        if aic_info_list:
            table_data[AIC_TABLE_TITLE] = aic_info_list
        else:
            table_data.pop(AIC_TABLE_TITLE)

    def __add_status_bus_info(self, table_data, device_id):
        accuracy_device = get_device(device_id)
        bus_v, ring_f, cpu_f, mate_f, l2_buf_f = accuracy_device.get_device_bus_info(
            device_id
        )
        bus_info_list = []
        self.__table_data_append(
            bus_info_list,
            ["Bus Voltage (MV)", bus_v],
            ConfigOptionName.BUS_VOLTAGE.value,
        )
        self.__table_data_append(
            bus_info_list,
            ["Ring Frequency (MHZ)", ring_f],
            ConfigOptionName.RING_FREQUENCY.value,
        )
        self.__table_data_append(
            bus_info_list,
            ["CPU Frequency (MHZ)", cpu_f],
            ConfigOptionName.CPU_FREQUENCY.value,
        )
        self.__table_data_append(
            bus_info_list,
            ["Mata Frequency (MHZ)", mate_f],
            ConfigOptionName.MATA_FREQUENCY.value,
        )
        self.__table_data_append(
            bus_info_list,
            ["L2buffer Frequency (MHZ)", l2_buf_f],
            ConfigOptionName.L2BUFFER_FREQUENCY.value,
        )
        if bus_info_list:
            table_data[BUS_TABLE_TITLE] = bus_info_list
        else:
            table_data.pop(BUS_TABLE_TITLE)

    def __add_status_memory_info(self, table_data, device_id):
        ddr_total, ddr_use = self.device_info.get_device_memory_info(device_id)
        hbm_total, hbm_use, _, hbm_bandwidth = get_device(
            device_id
        ).get_device_hbm_info(device_id)

        memory_info_list = []
        if ddr_total != NOT_SUPPORT:
            ddr_bandwidth = self.device_info.get_device_utilization_rate(
                device_id, MEM_BANDWIDTH_USE
            )
            ddr_frequency = self.device_info.get_device_frequency(
                device_id, MEMORY_FREQUENCY
            )
            self.__table_data_append(
                memory_info_list,
                ["DDR Total (MB)", ddr_total],
                ConfigOptionName.DDR_TOTAL.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["DDR Used (MB)", ddr_use],
                ConfigOptionName.DDR_USED.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["DDR Bandwidth Usage (%)", ddr_bandwidth],
                ConfigOptionName.DDR_BANDWIDTH.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["DDR Frequency (MHZ)", ddr_frequency],
                ConfigOptionName.DDR_FREQUENCY.value,
            )

        if hbm_total != NOT_SUPPORT:
            hbm_v, hbm_f = self.device_info.get_device_hbm_volt_freq(device_id)
            if hbm_f == NOT_SUPPORT:
                hbm_f = self.device_info.get_device_frequency(device_id, HBM_FREQUENCY)
            self.__table_data_append(
                memory_info_list,
                ["HBM Total (MB)", hbm_total],
                ConfigOptionName.HBM_TOTAL.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["HBM Used (MB)", hbm_use],
                ConfigOptionName.HBM_USED.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["HBM Bandwidth Usage (%)", hbm_bandwidth],
                ConfigOptionName.HBM_BANDWIDTH_USE.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["HBM Frequency (MHZ)", hbm_f],
                ConfigOptionName.HBM_FREQUENCY.value,
            )
            self.__table_data_append(
                memory_info_list,
                ["HBM Voltage (MV)", hbm_v],
                ConfigOptionName.HBM_VOLTAGE.value,
            )

        if memory_info_list:
            table_data[MEM_TABLE_TITLE] = memory_info_list
        else:
            table_data.pop(MEM_TABLE_TITLE)

    def get_status_info(self, device_id, write_file=False):
        """
        return status info report
        """
        table_data = {
            NONE: [],
            CPU_TABLE_TITLE: [],
            AIC_TABLE_TITLE: [],
            BUS_TABLE_TITLE: [],
            MEM_TABLE_TITLE: [],
        }
        # add public information
        self._chip_info = self.device_info.get_chip_info(device_id)
        self.__table_data_append(
            table_data[NONE],
            ["Chip Name", self._chip_info],
            ConfigOptionName.CHIP_NAME.value,
        )
        self.__table_data_append(
            table_data[NONE],
            ["Power (W)", self.device_info.get_device_power(device_id)],
            ConfigOptionName.POWER.value,
        )
        self.__table_data_append(
            table_data[NONE],
            [
                "Temperature (C)",
                get_device(device_id).get_device_temperature(device_id),
            ],
            ConfigOptionName.TEMPERATURE.value,
        )
        self.__table_data_append(
            table_data[NONE],
            ["health", self.device_info.get_device_health(device_id)],
            ConfigOptionName.HEALTH.value,
        )

        # add cpu information
        self.__add_status_cpu_info(table_data=table_data, device_id=device_id)

        # add aicore information
        self.__add_status_aic_info(table_data=table_data, device_id=device_id)

        # add bus information
        self.__add_status_bus_info(table_data=table_data, device_id=device_id)

        # add memory information
        self.__add_status_memory_info(table_data=table_data, device_id=device_id)

        # Delete the key whose value is empty.
        for key, value in list(table_data.items()):
            if not value:
                table_data.pop(key)

        table_header = [[f"Device ID: {device_id}", "INFORMATION"]]
        table_string = generate_report(table_header, table_data)
        if write_file:
            status_file = os.path.join(self.output_root_path, "status_info.txt")
            f.append_write_file(status_file, table_string)
        else:
            sys.stdout.write(table_string)

    @timeout_decorator(GET_DEVICES_INFO_TIMEOUT)
    def run_info(self, run_mode, device_id):
        if run_mode == "hardware":
            self.get_hardware_info()
        elif run_mode == "software":
            self.get_software_info()
        elif run_mode == "status":
            self.get_status_info(device_id)

    def run(self):
        run_mode = ParamDict().get_arg("run_mode")
        device_id = (
            ParamDict().get_arg("device_id") if ParamDict().get_arg("device_id") else 0
        )
        try:
            self.run_info(run_mode, device_id)
        except TimeoutError:
            log_error(
                f"Timeout in retrieving the {device_id} chip status, Please check for malfunctions."
            )
            return False
        return True

    def write_info(self):
        self.get_hardware_info(write_file=True)
        self.get_software_info(write_file=True)
        for device_id in range(self.device_num):
            self.get_status_info(device_id, write_file=True)
