#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------

from functools import partial
import os
import stat
import struct
import tempfile

from common import log_error, log_info, log_warning
from common.const import (
    BALANCE_ALGORITHM_MAP,
    DL_PORT_RX_VL_NUM,
    DSMI_UB_PORT_NUM,
    STATS_ITEM_NUM,
    UB_ENTIRE_STATUS_MAP,
    UB_PORT_STATUS_MAP,
    UBQOS_MAX_SL_NUM,
)

__all__ = ["ub_file_names", "convert_ub_files", "parse_ub_in_place"]

ub_file_names = [
    "ubnl_dfx_statistic",
    "ubnl_dfx_ssu_schedule",
    "ubnl_dfx_config_item",
    "ubmem_daw",
    "ubtpl_acl_src",
    "sl_to_vl",
]

# Exceeds the largest valid UB binary (uint16 ACL table ~3.25 MiB) while
# rejecting corrupted oversized files before allocation.
_MAX_BIN_FILE_SIZE = 4 * 1024 * 1024

_PORT_STATUS_STRUCT = struct.Struct(f"I{DSMI_UB_PORT_NUM}I")
_PORT_PERF_RSV_BYTES = struct.calcsize("28I")
_PORT_PERF_HALF_STRUCT = struct.Struct(
    f"4I{DL_PORT_RX_VL_NUM}I{DL_PORT_RX_VL_NUM}I{_PORT_PERF_RSV_BYTES}x"
)
_PORT_PERF_SIZE = _PORT_PERF_HALF_STRUCT.size * 2

# Native "I" + "64sQ" * N places 4-byte alignment padding before the first Q;
# splitting item 0 ("I64sQ") from subsequent items ("64sQ") matches that layout.
_UBNL_DFX_COUNT_STRUCT = struct.Struct("I")
_UBNL_DFX_FIRST_ITEM_STRUCT = struct.Struct("I64sQ")
_UBNL_DFX_ITEM_STRUCT = struct.Struct("64sQ")
_UBNL_DFX_EXPECTED_SIZE = (
    _UBNL_DFX_FIRST_ITEM_STRUCT.size + (STATS_ITEM_NUM - 1) * _UBNL_DFX_ITEM_STRUCT.size
)

_UBMEM_DAW_STRUCT = struct.Struct("4B")
_UBTPL_ACL_HEAD_STRUCT = struct.Struct("HHI8x")
_UBTPL_ACL_ENTRY_STRUCT = struct.Struct("IH2xB3x4IIBI12x")
_SL_TO_VL_STRUCT = struct.Struct(f"2I{UBQOS_MAX_SL_NUM * 2}H")


def _remove_silent(path):
    try:
        os.unlink(path)
    except OSError:
        return


def _current_umask():
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


def _resolve_target_mode(txt_file_path):
    try:
        return stat.S_IMODE(os.stat(txt_file_path).st_mode)
    except OSError:
        return 0o666 & ~_current_umask()


def _apply_target_mode(fd, txt_file_path):
    if hasattr(os, "fchmod"):
        os.fchmod(fd, _resolve_target_mode(txt_file_path))


def _write_text_atomic(txt_file_path, content):
    target_dir = os.path.dirname(os.path.abspath(txt_file_path))
    fd, tmp_path = tempfile.mkstemp(prefix=".ub_parse_", suffix=".tmp", dir=target_dir)
    try:
        _apply_target_mode(fd, txt_file_path)
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_f:
            fd = None
            tmp_f.write(content)
        os.replace(tmp_path, txt_file_path)
    except BaseException:
        if fd is not None:
            os.close(fd)
        _remove_silent(tmp_path)
        raise


def _checked_file_size(bin_f):
    file_stat = os.fstat(bin_f.fileno())
    if not stat.S_ISREG(file_stat.st_mode):
        return None
    if file_stat.st_size > _MAX_BIN_FILE_SIZE:
        raise ValueError(
            f"Binary size {file_stat.st_size} exceeds limit {_MAX_BIN_FILE_SIZE} bytes"
        )
    return file_stat.st_size


def _read_fixed_binary(bin_file_path, expected_size):
    with open(bin_file_path, "rb") as bin_f:
        file_size = _checked_file_size(bin_f)
        if file_size is not None and file_size < expected_size:
            raise ValueError(
                f"Binary expected {expected_size} bytes, actual {file_size} bytes"
            )
        bin_data = bin_f.read(expected_size)
    if len(bin_data) < expected_size:
        raise ValueError(
            f"Binary expected {expected_size} bytes, actual {len(bin_data)} bytes"
        )
    return bin_data


def _commit_output(bin_file_path, txt_file_path, label, content):
    try:
        _write_text_atomic(txt_file_path, content)
    except (OSError, TypeError) as err:
        log_error(f"Unexpected error: {label} {txt_file_path} {err}")
        return False
    log_info(
        f"Conversion successful! {bin_file_path} has been converted to "
        f"text file {txt_file_path}"
    )
    return True


def _run_converter(bin_file_path, txt_file_path, label, parser):
    try:
        content = parser(bin_file_path)
    except FileNotFoundError:
        log_warning(f"Error: {bin_file_path} not found")
        return False
    except (struct.error, ValueError) as err:
        log_error(f"Parse error: {label} {bin_file_path} {err}")
        return False
    except (OSError, TypeError, IndexError, KeyError) as err:
        log_error(f"Unexpected error: {label} {bin_file_path} {err}")
        return False
    return _commit_output(bin_file_path, txt_file_path, label, content)


def _parse_port_status(bin_file_path):
    bin_data = _read_fixed_binary(bin_file_path, _PORT_STATUS_STRUCT.size)
    unpacked_data = _PORT_STATUS_STRUCT.unpack_from(memoryview(bin_data), 0)
    link_status = unpacked_data[0]
    ub_link_desc = UB_ENTIRE_STATUS_MAP.get(
        link_status, f"Unknown status (Value: {link_status})"
    )
    lines = [
        "=== DSMI UB Port Status Data ===\n\n",
        "1. Overall UB Link Status:\n",
        f"   Status Value: {link_status} -> {ub_link_desc}\n\n",
        f"2. Status of Each UB Port (Total {DSMI_UB_PORT_NUM} ports):\n",
        "   Port No | Status Val | Status Description\n",
        "   --------|------------|-------------------\n",
    ]
    for port_idx in range(DSMI_UB_PORT_NUM):
        status_val = unpacked_data[1 + port_idx]
        status_desc = UB_PORT_STATUS_MAP.get(
            status_val, f"Unknown status (Value: {status_val})"
        )
        lines.append(f"   {port_idx:7d} | {status_val:10d} | {status_desc}\n")
    return "".join(lines)


def _convert_ub_port_status(bin_file_path, txt_file_path):
    return _run_converter(
        bin_file_path, txt_file_path, "port_status", _parse_port_status
    )


def _unpack_perf_half(view, offset):
    half = _PORT_PERF_HALF_STRUCT.unpack_from(view, offset)
    total = (half[1] << 32) | half[0]
    peak = (half[3] << 32) | half[2]
    vl_cnt = half[4 : 4 + DL_PORT_RX_VL_NUM]
    vl_max = half[4 + DL_PORT_RX_VL_NUM : 4 + 2 * DL_PORT_RX_VL_NUM]
    return total, peak, vl_cnt, vl_max


def _parse_port_perf_test(bin_file_path):
    bin_data = _read_fixed_binary(bin_file_path, _PORT_PERF_SIZE)
    view = memoryview(bin_data)
    rx_cnt, rx_max, rx_vl_cnt, rx_vl_max = _unpack_perf_half(view, 0)
    tx_cnt, tx_max, tx_vl_cnt, tx_vl_max = _unpack_perf_half(
        view, _PORT_PERF_HALF_STRUCT.size
    )
    lines = [
        "=== MAMI Port Performance Test Counter ===\n",
        f"RX Total: 0x{rx_cnt:016X} ({rx_cnt}) | RX Max: 0x{rx_max:016X} ({rx_max})\n",
        f"TX Total: 0x{tx_cnt:016X} ({tx_cnt}) | TX Max: 0x{tx_max:016X} ({tx_max})\n\n",
        f"{'VL':<4}|{'RX Cnt':<20}|{'RX Max':<20}|{'TX Cnt':<20}|{'TX Max':<20}\n"
        f"{'-' * 90}\n",
    ]
    for i in range(DL_PORT_RX_VL_NUM):
        lines.append(
            f"{i:<4}|{rx_vl_cnt[i]:<20}|{rx_vl_max[i]:<20}|"
            f"{tx_vl_cnt[i]:<20}|{tx_vl_max[i]:<20}\n"
        )
    return "".join(lines)


def _convert_ub_port_perf_test(bin_file_path, txt_file_path):
    return _run_converter(
        bin_file_path, txt_file_path, "port_perf_test", _parse_port_perf_test
    )


def _decode_stat_name(name_raw):
    name = name_raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace").strip()
    return name or "Unnamed_Stat"


def _unpack_ubnl_dfx_items(view, count):
    if count == 0:
        return []
    _, first_name, first_value = _UBNL_DFX_FIRST_ITEM_STRUCT.unpack_from(view, 0)
    items = [(_decode_stat_name(first_name), first_value)]
    offset = _UBNL_DFX_FIRST_ITEM_STRUCT.size
    step = _UBNL_DFX_ITEM_STRUCT.size
    for _ in range(1, count):
        name_raw, value = _UBNL_DFX_ITEM_STRUCT.unpack_from(view, offset)
        items.append((_decode_stat_name(name_raw), value))
        offset += step
    return items


def _parse_ubnl_dfx(bin_file_path, dfx_type):
    bin_data = _read_fixed_binary(bin_file_path, _UBNL_DFX_EXPECTED_SIZE)
    view = memoryview(bin_data)
    count = _UBNL_DFX_COUNT_STRUCT.unpack_from(view, 0)[0]
    if count > STATS_ITEM_NUM:
        raise ValueError(f"Stats item count {count} exceeds maximum {STATS_ITEM_NUM}")
    stats_items = _unpack_ubnl_dfx_items(view, count)
    lines = [
        f"=== MAMI {dfx_type} Data (UBNL DFX) ===\n",
        f"Reported Count (from struct): {count}\n",
        "-" * 90 + "\n",
        f"{'Index':<6} | {'Stats Name':<40} | {'64-bit Value':<20}\n",
        f"{'------':<6} | {'----------------------------------------':<40} | "
        f"{'--------------------':<20}\n",
    ]
    for idx, (name, value) in enumerate(stats_items, 1):
        lines.append(f"{idx:<6} | {name:<40} | {value:<20}\n")
    return "".join(lines)


def _convert_ub_ubnl_dfx(bin_file_path, txt_file_path, dfx_type):
    return _run_converter(
        bin_file_path,
        txt_file_path,
        f"ubnl_dfx {dfx_type}",
        partial(_parse_ubnl_dfx, dfx_type=dfx_type),
    )


def _parse_ubmem_daw(bin_file_path):
    bin_data = _read_fixed_binary(bin_file_path, _UBMEM_DAW_STRUCT.size)
    tpl_id, alg, start_bit, reserved = _UBMEM_DAW_STRUCT.unpack_from(
        memoryview(bin_data), 0
    )
    algorithm_desc = BALANCE_ALGORITHM_MAP.get(alg, f"Unknown algorithm (value: {alg})")
    lines = [
        "=== MAMI Dynamic Address Window (DAW) Table Properties ===\n\n",
        "DAW Table Configuration:\n",
        "--------------------------------------------------------\n",
        f"Template ID: {tpl_id} (Defined by BIOS, used by control plane)\n",
        f"Balance Algorithm: {alg} -> {algorithm_desc}\n",
        f"Balance Start Bit: {start_bit} (Lowest address bit for hash)\n",
        f"Reserved Field: {reserved} (For struct alignment)\n",
    ]
    return "".join(lines)


def _convert_ub_ubmem_daw(bin_file_path, txt_file_path):
    return _run_converter(bin_file_path, txt_file_path, "ubmem_daw", _parse_ubmem_daw)


def _validate_acl_body_size(head_size, body_size, file_size):
    expected_size = head_size + body_size
    if expected_size > _MAX_BIN_FILE_SIZE:
        raise ValueError(
            f"Binary expected {expected_size} bytes, limit {_MAX_BIN_FILE_SIZE} bytes"
        )
    if file_size is not None and file_size < expected_size:
        raise ValueError(
            f"Binary expected {expected_size} bytes, actual {file_size} bytes"
        )
    return expected_size


def _read_ubtpl_acl_binary(bin_file_path):
    head_size = _UBTPL_ACL_HEAD_STRUCT.size
    with open(bin_file_path, "rb") as bin_f:
        file_size = _checked_file_size(bin_f)
        head_data = bin_f.read(head_size)
        if len(head_data) < head_size:
            raise ValueError(
                f"Binary too short! expected >={head_size}B, act {len(head_data)}B"
            )
        num, flag_rsv, end_idx = _UBTPL_ACL_HEAD_STRUCT.unpack_from(head_data, 0)
        body_size = num * _UBTPL_ACL_ENTRY_STRUCT.size
        expected_size = _validate_acl_body_size(head_size, body_size, file_size)
        body = bin_f.read(body_size)
    if len(body) < body_size:
        actual_size = head_size + len(body)
        raise ValueError(
            f"Binary expected {expected_size} bytes, actual {actual_size} bytes"
        )
    return num, flag_rsv, end_idx, body


def _parse_ubtpl_acl_src(bin_file_path):
    num, flag_rsv, end_idx, body = _read_ubtpl_acl_binary(bin_file_path)
    more_flag = flag_rsv & 0x01
    lines = [
        "=== UBTPL Source ACL Config (Support 128/20bit EID) ===\n",
        f"Return Count: {num} | More Flag: {more_flag} (0=No/1=Yes)\n",
        f"End Index: 0x{end_idx:08X} ({end_idx})\n",
        f"{'-' * 130}\n",
        f"{'Idx':<4}|{'PlaneId':<10}|{'UEIdx':<8}|{'EidFlag':<8}|{'EID':<32}|"
        f"{'TransType':<10}|{'AclType':<8}|{'AclGrpId':<10}\n",
        f"{'-' * 4}|{'-' * 10}|{'-' * 8}|{'-' * 8}|{'-' * 32}|"
        f"{'-' * 10}|{'-' * 8}|{'-' * 10}\n",
    ]
    view = memoryview(body)
    unpack_entry = _UBTPL_ACL_ENTRY_STRUCT.unpack_from
    step = _UBTPL_ACL_ENTRY_STRUCT.size
    for idx in range(num):
        entry = unpack_entry(view, idx * step)
        eid_flag = entry[2]
        eid_hex = (
            f"{entry[3]:08X}{entry[4]:08X}{entry[5]:08X}{entry[6]:08X}"
            if eid_flag == 0
            else f"{entry[3] & 0x000FFFFF:05X}"
        )
        lines.append(
            f"{idx:<4}|{entry[0]:<10}|{entry[1]:<8}|{eid_flag:<8}|{eid_hex:<32}|"
            f"{entry[7]:<10}|{entry[8]:<8}|{entry[9] & 0x00FFFFFF:<10}\n"
        )
    return "".join(lines)


def _convert_ub_ubtpl_acl_src(bin_file_path, txt_file_path):
    return _run_converter(
        bin_file_path, txt_file_path, "ubtpl_acl_src", _parse_ubtpl_acl_src
    )


def _parse_sl_to_vl(bin_file_path):
    expected_size = _SL_TO_VL_STRUCT.size
    bin_data = _read_fixed_binary(bin_file_path, expected_size)
    unpacked = _SL_TO_VL_STRUCT.unpack_from(memoryview(bin_data), 0)
    plane_id, raw_num = unpacked[0], unpacked[1]
    num = min(raw_num, UBQOS_MAX_SL_NUM)
    lines = [
        "=== UBQOS SL to VL Mapping Configuration ===\n",
        f"Plane ID: {plane_id} | Valid Config Num: {num} (Max: {UBQOS_MAX_SL_NUM})\n",
        f"Struct Total Size: {expected_size} bytes\n{'-' * 60}\n",
        f"{'Idx':<6}|{'SL(0-15)':<10}|{'VL(0-15)':<10}|{'Status':<10}\n",
        f"{'-' * 6}|{'-' * 10}|{'-' * 10}|{'-' * 10}\n",
    ]
    for idx in range(UBQOS_MAX_SL_NUM):
        sl_val = unpacked[2 + 2 * idx]
        vl_val = unpacked[3 + 2 * idx]
        status = "Valid" if idx < num else "Reserved"
        lines.append(f"{idx:<6}|{sl_val:<10}|{vl_val:<10}|{status:<10}\n")
    return "".join(lines)


def _convert_ub_sl_to_vl(bin_file_path, txt_file_path):
    return _run_converter(bin_file_path, txt_file_path, "sl_to_vl", _parse_sl_to_vl)


_CONVERTER_MAP = {
    "port_status": (_convert_ub_port_status, ()),
    "port_perf_test": (_convert_ub_port_perf_test, ()),
    "ubnl_dfx_statistic": (_convert_ub_ubnl_dfx, ("Statistic",)),
    "ubnl_dfx_ssu_schedule": (_convert_ub_ubnl_dfx, ("Ssu Schedule",)),
    "ubnl_dfx_config_item": (_convert_ub_ubnl_dfx, ("Config Item",)),
    "ubmem_daw": (_convert_ub_ubmem_daw, ()),
    "ubtpl_acl_src": (_convert_ub_ubtpl_acl_src, ()),
    "sl_to_vl": (_convert_ub_sl_to_vl, ()),
}


def _convert_ub_file(bin_file_path, txt_file_path, ub_file_name):
    entry = _CONVERTER_MAP.get(ub_file_name)
    if entry is None:
        log_warning(f"No converter for ub file: {ub_file_name}, skip it.")
        return False
    convert_func, extra_args = entry
    return convert_func(bin_file_path, txt_file_path, *extra_args)


def convert_ub_files(bin_dir, txt_dir):
    for ub_file_name in ub_file_names:
        bin_file_path = os.path.join(bin_dir, ub_file_name + ".bin")
        txt_file_path = os.path.join(txt_dir, ub_file_name + ".txt")
        _convert_ub_file(bin_file_path, txt_file_path, ub_file_name)


def _remove_parsed_bin(bin_file_path):
    try:
        os.remove(bin_file_path)
    except OSError as err:
        log_error("Remove %s failed: %s" % (bin_file_path, err))
        return False
    return True


def _parse_single_ub_file(root, file_name, target_names):
    file_base, file_ext = os.path.splitext(file_name)
    if file_ext != ".bin":
        return True
    if file_base not in target_names:
        return True
    bin_file_path = os.path.join(root, file_name)
    txt_file_path = os.path.join(root, file_base + ".txt")
    if not _convert_ub_file(bin_file_path, txt_file_path, file_base):
        return True
    return _remove_parsed_bin(bin_file_path)


def _parse_dir_ub_files(root, files, target_names):
    parse_ok = True
    for file_name in files:
        if not _parse_single_ub_file(root, file_name, target_names):
            parse_ok = False
    return parse_ok


def parse_ub_in_place(ub_info_dir):
    if not os.path.isdir(ub_info_dir):
        return False

    target_names = frozenset(ub_file_names)
    parse_result = True
    for root, _, files in os.walk(ub_info_dir):
        if not _parse_dir_ub_files(root, files, target_names):
            parse_result = False
    return parse_result
