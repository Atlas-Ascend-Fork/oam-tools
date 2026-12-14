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

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import math
import os
import struct

from common import FileOperate as f
from common import log_error, log_warning
from common.task_common import out_progress_bar

MAGIC_VERSION_INFO = {"2": "0xd928", "3": "0xd928"}

NS_TO_S = 1000000000
US_PER_S = 1000000
FREQ_GHZ_TO_KHZ = 1000000
TS_CACHE_MAX_SIZE = 64
MAX_PARSE_WORKERS = 8

TRACE_STRUCT_FIELD_TYPE_CHAR = 0
TRACE_STRUCT_FIELD_TYPE_INT8 = 1
TRACE_STRUCT_FIELD_TYPE_UINT8 = 2
TRACE_STRUCT_FIELD_TYPE_INT16 = 3
TRACE_STRUCT_FIELD_TYPE_UINT16 = 4
TRACE_STRUCT_FIELD_TYPE_INT32 = 5
TRACE_STRUCT_FIELD_TYPE_UINT32 = 6
TRACE_STRUCT_FIELD_TYPE_INT64 = 7
TRACE_STRUCT_FIELD_TYPE_UINT64 = 8
TRACE_STRUCT_ARRAY_TYPE_CHAR = 100
TRACE_STRUCT_ARRAY_TYPE_INT8 = 101
TRACE_STRUCT_ARRAY_TYPE_UINT8 = 102
TRACE_STRUCT_ARRAY_TYPE_INT16 = 103
TRACE_STRUCT_ARRAY_TYPE_UINT16 = 104
TRACE_STRUCT_ARRAY_TYPE_INT32 = 105
TRACE_STRUCT_ARRAY_TYPE_UINT32 = 106
TRACE_STRUCT_ARRAY_TYPE_INT64 = 107
TRACE_STRUCT_ARRAY_TYPE_UINT64 = 108
TRACE_STRUCT_BOOL = 10001

TRACE_STRUCT_SHOW_MODE_DEC = 0
TRACE_STRUCT_SHOW_MODE_BIN = 1
TRACE_STRUCT_SHOW_MODE_HEX = 2
TRACE_STRUCT_SHOW_MODE_CHAR = 3

UNPACK = {
    TRACE_STRUCT_FIELD_TYPE_CHAR: ["s", 1],
    TRACE_STRUCT_FIELD_TYPE_INT8: ["b", 1],
    TRACE_STRUCT_FIELD_TYPE_UINT8: ["B", 1],
    TRACE_STRUCT_FIELD_TYPE_INT16: ["h", 2],
    TRACE_STRUCT_FIELD_TYPE_UINT16: ["H", 2],
    TRACE_STRUCT_FIELD_TYPE_INT32: ["i", 4],
    TRACE_STRUCT_FIELD_TYPE_UINT32: ["I", 4],
    TRACE_STRUCT_FIELD_TYPE_INT64: ["q", 8],
    TRACE_STRUCT_FIELD_TYPE_UINT64: ["Q", 8],
    TRACE_STRUCT_ARRAY_TYPE_CHAR: ["s", 1],
    TRACE_STRUCT_ARRAY_TYPE_INT8: ["b", 1],
    TRACE_STRUCT_ARRAY_TYPE_UINT8: ["B", 1],
    TRACE_STRUCT_ARRAY_TYPE_INT16: ["h", 2],
    TRACE_STRUCT_ARRAY_TYPE_UINT16: ["H", 2],
    TRACE_STRUCT_ARRAY_TYPE_INT32: ["i", 4],
    TRACE_STRUCT_ARRAY_TYPE_UINT32: ["I", 4],
    TRACE_STRUCT_ARRAY_TYPE_INT64: ["q", 8],
    TRACE_STRUCT_ARRAY_TYPE_UINT64: ["Q", 8],
    TRACE_STRUCT_BOOL: ["?", 1],
}

_CHAR_TYPES = (TRACE_STRUCT_FIELD_TYPE_CHAR, TRACE_STRUCT_ARRAY_TYPE_CHAR)
_DATA_PARSE_ERR = (
    "Unable to parse data, check whether the version matches "
    "or whether the file content is complete."
)
_DATA_LEN_ERR = "The data type or data length is incorrect and cannot be parsed."

# Precompiled binary layouts avoid repeated format compilation on hot paths.
_STRUCT_DEF_STRUCT = struct.Struct("<32sIB3x")
_STRUCT_ITEM_STRUCT = struct.Struct("<32sBBH4x")
_RECORD_HEAD_STRUCT = struct.Struct("<QI?B2x")
_SCALAR_STRUCTS = {
    field_type: struct.Struct(f"<{fmt}") for field_type, (fmt, _) in UNPACK.items()
}


@lru_cache(maxsize=256)
def _get_array_struct(fmt, count):
    return struct.Struct(f"<{count}{fmt}")


def _get_unpack_struct(num_type, num):
    if num == 1:
        return _SCALAR_STRUCTS[num_type]
    return _get_array_struct(UNPACK[num_type][0], num)


def _read_bytes(fp, byte_len):
    try:
        return fp.read(byte_len)
    except Exception as e:
        raise ValueError(_DATA_PARSE_ERR) from e


def _unpack_exact(fp, packer):
    raw = _read_bytes(fp, packer.size)
    try:
        return packer.unpack(raw)
    except struct.error as e:
        raise ValueError(_DATA_PARSE_ERR) from e


def _format_radix(mode, value):
    # The mode byte is read straight from the trace file, so a truncated or
    # foreign file can pair a numeric mode with a non-numeric value.
    try:
        number = int(value)
    except (TypeError, ValueError):
        return str(value)
    return bin(number) if mode == TRACE_STRUCT_SHOW_MODE_BIN else hex(number)


def trace_show_mode(mode, value):
    if mode in (TRACE_STRUCT_SHOW_MODE_BIN, TRACE_STRUCT_SHOW_MODE_HEX):
        return _format_radix(mode, value)
    return str(value)


def _resolve_item_count(item_type, elem_size, item_length, txt_size):
    effective = min(item_length, txt_size)
    if item_type < TRACE_STRUCT_ARRAY_TYPE_CHAR:
        if effective < elem_size:
            raise ValueError(_DATA_LEN_ERR)
        return 1, elem_size
    if effective % elem_size != 0:
        raise ValueError(_DATA_LEN_ERR)
    return effective // elem_size, effective


def _resolve_item_layout(item_name, item_type, item_length, txt_size):
    unpack_info = UNPACK.get(item_type)
    if unpack_info is None:
        raise ValueError(
            f"The data type {item_name}(type {item_type}) is not supported, "
            "check whether the version matches or whether the file content "
            "is complete."
        )
    if min(item_length, txt_size) <= 0:
        return 0, 0
    return _resolve_item_count(item_type, unpack_info[1], item_length, txt_size)


def _format_char_bytes(raw_bytes, item_mode):
    # Match the legacy per-byte .decode() contract: bytes >= 0x80 (including
    # multi-byte UTF-8 sequences such as b"\xc3\xa9") must raise UnicodeDecodeError.
    text = raw_bytes.decode("ascii")
    if item_mode in (TRACE_STRUCT_SHOW_MODE_BIN, TRACE_STRUCT_SHOW_MODE_HEX):
        # Preserve per-character conversion for numeric display modes on char arrays.
        return "".join(_format_radix(item_mode, ch) for ch in text)
    return text


def _format_numeric_values(values, item_mode):
    if item_mode == TRACE_STRUCT_SHOW_MODE_BIN:
        return ", ".join(map(bin, values))
    if item_mode == TRACE_STRUCT_SHOW_MODE_HEX:
        return ", ".join(map(hex, values))
    return ", ".join(map(str, values))


def _unpack_and_format_item(buf, offset, item_type, item_mode, count, use_byte):
    if item_type in _CHAR_TYPES:
        end = offset + use_byte
        if end > len(buf):
            raise ValueError(_DATA_PARSE_ERR)
        return _format_char_bytes(buf[offset:end], item_mode)
    try:
        packer = _get_unpack_struct(item_type, count)
        values = packer.unpack_from(buf, offset)
    except Exception as e:
        raise ValueError(_DATA_PARSE_ERR) from e
    return _format_numeric_values(values, item_mode)


def _compute_timestamp_ns(real_time, cycle, cpu_freq):
    if cpu_freq != 0:
        return real_time + (cycle / cpu_freq) * FREQ_GHZ_TO_KHZ
    return real_time + cycle


def _format_timestamp(timestamp_ns, trace_timezone, sec_cache):
    # Match datetime.fromtimestamp microsecond rounding while caching the
    # per-file YYYY-MM-DD HH:MM:SS prefix for events within the same second.
    ts_seconds = timestamp_ns / NS_TO_S
    sec = math.floor(ts_seconds)
    us = round((ts_seconds - sec) * US_PER_S)
    if us >= US_PER_S:
        sec += 1
        us -= US_PER_S
    prefix = sec_cache.get(sec)
    if prefix is None:
        if len(sec_cache) >= TS_CACHE_MAX_SIZE:
            sec_cache.clear()
        prefix = datetime.fromtimestamp(sec, tz=trace_timezone).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        sec_cache[sec] = prefix
    return f"{prefix}.{us // 1000:03d}"


def _format_record_from_buf(payload, item_lists, txt_size):
    fields = []
    offset = 0
    for item_name, item_type, item_mode, item_length in item_lists:
        count, use_byte = _resolve_item_layout(
            item_name, item_type, item_length, txt_size - offset
        )
        if count == 0:
            fields.append(f"{item_name}[]")
            continue
        formatted = _unpack_and_format_item(
            payload, offset, item_type, item_mode, count, use_byte
        )
        fields.append(f"{item_name}[{formatted}]")
        offset += use_byte
    return fields


def _build_record_line(time_str, struct_name, fields):
    if fields:
        return f"{time_str} {struct_name}: {', '.join(fields)}\n"
    return f"{time_str} {struct_name}\n"


def _collect_bin_files(atrace_dirs):
    bin_files = []
    for dirs, _, files in atrace_dirs:
        for file_name in files:
            # Skipped files must not advance the progress numerator,
            # otherwise 2 .bin + 3 others reports 200%.
            if file_name.endswith(".bin"):
                bin_files.append(os.path.join(dirs, file_name))
    return bin_files


def _submit_batch(executor, bin_files, is_file):
    futures = {}
    for trace_file in bin_files:
        parser = ParseTrace(is_file=is_file)
        futures[executor.submit(parser.start_parse_file, trace_file)] = trace_file
    return futures


def _report_intermediate_progress(count, completed):
    if count > 0 and completed < count:
        out_progress_bar(count, completed)


class ParseTrace:
    def __init__(self, is_file=False):
        self.is_file = is_file

    def error(self, msg):
        if getattr(self, "is_file", False):
            log_error(msg)

    def warning(self, msg):
        if getattr(self, "is_file", False):
            log_warning(msg)

    @staticmethod
    def write_res_txt(msg_txt, trace_file):
        trace_file = os.path.splitext(trace_file)[0] + ".txt"
        with open(trace_file, "w", encoding="utf-8") as fw:
            fw.write(msg_txt.replace("\x00", ""))

    @staticmethod
    def get_struct_data(fp, num, num_type):
        try:
            packer = _get_unpack_struct(num_type, num)
            data = packer.unpack(fp.read(packer.size))
        except Exception as e:
            raise ValueError(_DATA_PARSE_ERR) from e
        if num_type in _CHAR_TYPES:
            return data[0].decode()
        return data[0] if num == 1 else data

    @staticmethod
    def get_res_data(fp, byte_len):
        _read_bytes(fp, byte_len)

    def parse_ctrl_head(self, fp, trace_file):
        """
        This is a parse control header information.
        """
        trace_file_name = trace_file.split(os.sep)[-1]
        # Obtains the magic and version information.
        magic, version = self.get_struct_data(fp, 2, TRACE_STRUCT_FIELD_TYPE_UINT32)
        if str(version) not in MAGIC_VERSION_INFO.keys() or MAGIC_VERSION_INFO[
            str(version)
        ] != str(hex(magic)):
            raise ValueError(
                f"The {trace_file_name} cannot be parsed, check the version."
            )

        _, _, _, trace_type = self.get_struct_data(fp, 4, TRACE_STRUCT_FIELD_TYPE_UINT8)
        if trace_type != 0:
            raise ValueError(
                f"The {trace_file_name} cannot be parsed, check trace type."
            )
        # Obtains the structSize and dataSize information.
        struct_size, data_size = self.get_struct_data(
            fp, 2, TRACE_STRUCT_FIELD_TYPE_UINT32
        )

        # Obtains realTime and the signed local UTC offset in minutes.
        tz_offset = self.get_struct_data(fp, 1, TRACE_STRUCT_FIELD_TYPE_INT32)
        real_time = self.get_struct_data(fp, 1, TRACE_STRUCT_FIELD_TYPE_UINT64)
        if str(version) == "3":
            cpu_freq = self.get_struct_data(fp, 1, TRACE_STRUCT_FIELD_TYPE_UINT64)
            self.get_res_data(fp, 8)
        else:
            cpu_freq = 0
            # reserve 16byte
            self.get_res_data(fp, 16)
        # record current location
        current = fp.tell()
        # skip to the end
        fp.seek(0, 2)
        offset_end = fp.tell() - current
        fp.seek(current)
        if offset_end <= struct_size:
            raise ValueError(
                f"The {trace_file_name} is incomplete and cannot be parsed."
            )
        if offset_end < (struct_size + data_size):
            self.warning(
                f"The {trace_file_name} data is incomplete, which may cause data loss."
            )
        return tz_offset, real_time, cpu_freq

    @staticmethod
    def _parse_struct_items(fp, item_num):
        item_lists = []
        for _ in range(item_num):
            raw_name, item_type, item_mode, item_length = _unpack_exact(
                fp, _STRUCT_ITEM_STRUCT
            )
            item_name = raw_name.decode().replace("\x00", "")
            item_lists.append([item_name, item_type, item_mode, item_length])
        return item_lists

    def parse_struct_segment(self, fp):
        """
        This is a parse data structure body information.
        """
        struct_dict = {}
        struct_count = self.get_struct_data(fp, 1, TRACE_STRUCT_FIELD_TYPE_UINT32)
        self.get_res_data(fp, 36)
        for _ in range(struct_count):
            raw_name, item_num, struct_type = _unpack_exact(fp, _STRUCT_DEF_STRUCT)
            struct_name = raw_name.decode().replace("\x00", "")
            struct_dict[struct_type] = {
                "struct_name": struct_name,
                "item_lists": self._parse_struct_items(fp, item_num),
            }
        return struct_dict

    def parse_msg_data(self, fp, item_list, txt_size):
        """
        Parse the data based on the item parameter.
        """
        item_name, item_type, item_mode, item_length = item_list
        count, use_byte = _resolve_item_layout(
            item_name, item_type, item_length, txt_size
        )
        if count == 0:
            return f"{item_name}[], ", 0
        raw = _read_bytes(fp, use_byte)
        formatted = _unpack_and_format_item(
            raw, 0, item_type, item_mode, count, use_byte
        )
        return f"{item_name}[{formatted}], ", use_byte

    def _format_record_from_fp(self, fp, item_lists, txt_size, msg_txt_size):
        fields = []
        use_msg_data = 0
        for item_list in item_lists:
            item_txt, use_byte = self.parse_msg_data(
                fp, item_list, txt_size - use_msg_data
            )
            fields.append(item_txt[:-2])
            use_msg_data += use_byte
        if msg_txt_size - use_msg_data > 0:
            self.get_res_data(fp, msg_txt_size - use_msg_data)
        return fields

    def _parse_single_record(self, fp, struct_dict, msg_txt_size, trace_ctx):
        cycle, txt_size, busy, struct_type = _unpack_exact(fp, _RECORD_HEAD_STRUCT)
        struct_info = None if busy else struct_dict.get(struct_type)
        if not struct_info:
            self.get_res_data(fp, msg_txt_size)
            return None
        real_time, cpu_freq, trace_timezone, sec_cache = trace_ctx
        timestamp_ns = _compute_timestamp_ns(real_time, cycle, cpu_freq)
        time_str = _format_timestamp(timestamp_ns, trace_timezone, sec_cache)
        item_lists = struct_info.get("item_lists")
        if txt_size <= msg_txt_size:
            payload = _read_bytes(fp, msg_txt_size)
            fields = _format_record_from_buf(payload, item_lists, txt_size)
        else:
            fields = self._format_record_from_fp(fp, item_lists, txt_size, msg_txt_size)
        return _build_record_line(time_str, struct_info.get("struct_name"), fields)

    def parse_data_segment(self, fp, trace_file):
        """
        This is a data parsing function that returns the parsed txt string.
        """
        tz_offset, real_time, cpu_freq = self.parse_ctrl_head(fp, trace_file)
        struct_dict = self.parse_struct_segment(fp)
        if not struct_dict:
            raise ValueError(
                "Failed to parse the data, check whether the file is complete."
            )
        trace_timezone = timezone(timedelta(minutes=tz_offset))
        _, msg_txt_size, msg_num, _ = self.get_struct_data(
            fp, 4, TRACE_STRUCT_FIELD_TYPE_UINT32
        )
        # Keep the second-level timestamp cache local to each file parse to avoid
        # cross-thread contention and state leakage across concurrent files.
        trace_ctx = (real_time, cpu_freq, trace_timezone, {})
        lines = []
        for _ in range(msg_num):
            line = self._parse_single_record(fp, struct_dict, msg_txt_size, trace_ctx)
            if line is not None:
                lines.append(line)
        return "".join(lines)

    def start_parse_file(self, trace_file, count=0, num=0):
        if count:
            out_progress_bar(count, num)
        msg_txt = self.parse(trace_file)
        if msg_txt:
            self.write_res_txt(msg_txt, trace_file)
            # The result .txt is already on disk, so a failed cleanup must not
            # fail the command on the single-file path (asys analyze -r trace --file).
            try:
                os.remove(trace_file)
            except OSError as err:
                log_warning(f"Remove {trace_file} failed: {err}")
            return True
        return False

    def parse(self, trace_file):
        msg_txt = ""
        try:
            with open(trace_file, "rb") as fp:
                msg_txt = self.parse_data_segment(fp, trace_file)
        except ValueError as e:
            # The batch collect path (collect_trace) builds ParseTrace with
            # is_file=False, where self.error() drops the message silently.
            # Log unconditionally so both entries leave the same trace.
            log_warning(f"Parse {trace_file} failed: {e}")
            self.error(e)
        except IOError:
            self.error(f"The {trace_file} cannot be read or cannot be found.")
        return msg_txt

    @staticmethod
    def _reap_future(future, trace_file):
        try:
            future.result()
        except Exception as err:
            log_warning(f"Parse {trace_file} failed: {err}")

    def _run_batch(self, bin_files, count):
        is_file = getattr(self, "is_file", False)
        # Keep concurrency >= 2 for multi-file synchronization while bounding threads.
        worker_count = min(MAX_PARSE_WORKERS, max(2, len(bin_files)))
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = _submit_batch(executor, bin_files, is_file)
            for completed, future in enumerate(as_completed(futures), 1):
                self._reap_future(future, futures[future])
                _report_intermediate_progress(count, completed)

    def run(self, trace_path, count=0):
        atrace_dirs = f.walk_dir(trace_path)
        if not atrace_dirs:
            return False
        bin_files = _collect_bin_files(atrace_dirs)
        if bin_files:
            self._run_batch(bin_files, count)
        # Emit final 100% only after every worker future completes and is reaped.
        out_progress_bar(count, count)
        return True


def collect_trace(output_root_path):
    trace_path = os.path.join(output_root_path, "dfx", "atrace")
    parse_trace = ParseTrace()
    parse_trace.run(trace_path)
