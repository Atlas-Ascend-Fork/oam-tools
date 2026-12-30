#!/usr/bin/env python
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2025 Huawei Technologies Co., Ltd. All Rights Reserved.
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
"""
Function:
DumpDataParser class. This class mainly involves the parser_dump_data function.
Copyright Information:
Huawei Technologies Co., Ltd. All Rights Reserved © 2020
"""

import importlib
import csv
import json
import os
import random
import re
import struct
import ctypes
import traceback
import sys
from typing import BinaryIO
import numpy as np
from ms_interface import utils
from ms_interface.constant import Constant
from ms_interface.aic_error_info import AicErrorInfo

_CUSTOM_DUMP_FILE_RE = re.compile(r"\.custom\.\d+$")


class ConstManager:
    UINT64_SIZE = 8
    UINT64_FMT = "Q"
    ONE_GB = 1 * 1024 * 1024 * 1024
    DATA_TYPE_TO_DTYPE_MAP = {
        "1": "float32",
        "2": "float16",
        "3": "int8",
        "4": "uint8",
        "5": "int16",
        "6": "uint16",
        "7": "int32",
        "8": "int64",
        "9": "uint32",
        "10": "uint64",
        "11": "bool",
        "12": "float64",
        "16": "complex64",
        "17": "complex128",
        # below dtype is not supported in native numpy
        "0": "undefined",
        "13": "string",
        "14": "dual_sub_int8",
        "15": "dual_sub_uint8",
        "18": "qint8",
        "19": "qint16",
        "20": "qint32",
        "21": "quint8",
        "22": "quint16",
        "23": "resource",
        "24": "string_ref",
        "25": "dual",
        "26": "variant",
        "27": "bfloat16",
        "28": "int4",
        "29": "uint1",
        "30": "int2",
        "31": "uint2",
        "32": "complex32",
        "33": "hifloat8",
        "34": "float8_e5m2",
        "35": "float8_e4m3fn",
        "36": "float8_e8m0",
        "37": "float6_e3m2",
        "38": "float6_e2m3",
        "39": "float4_e2m1",
        "40": "float4_e1m2",
        "41": "hifloat4",
        "42": "hifloat4_scale",
    }

    COMMON_DTYPE = ["float32", "float16", "bfloat16", "int32", "int64"]
    VALID_DTYPES = list(DATA_TYPE_TO_DTYPE_MAP.values())
    # dtypes numpy can represent by itself, data of these dtypes is saved as .npy
    NUMPY_NATIVE_DTYPES = {
        "float32",
        "float16",
        "float64",
        "int8",
        "uint8",
        "int16",
        "uint16",
        "int32",
        "uint32",
        "int64",
        "uint64",
        "bool",
        "complex64",
        "complex128",
    }
    # dtypes numpy can represent once the third party extension is imported
    NUMPY_EXT_DTYPES = {"bfloat16"}
    # the op attr name carrying the user tag in the dump file header
    USER_TAG_ATTR_NAME = "user_tag"


class DumpDataParser:
    """
    The class for dump data parser
    """

    def __init__(
        self,
        dump_path,
        info: AicErrorInfo,
        dest_dtype="",
        output_path="",
        custom_dump_files=None,
        primary_dump_files=None,
    ):
        self.dump_path = dump_path
        self.info = info
        self.input_data_list = []
        self.output_data_list = []
        self.workspace_data_list = []
        self.bin_data_list = []
        self.dfx_message = ""
        self.output_path = os.path.realpath(output_path) if output_path else ""
        self.parse_types = ["input", "output", "space"]
        self.dest_dtype = dest_dtype
        # 用户自定义dump文件（user_tag仅存在于其中），与原始dump格式一致
        self.custom_dump_files = list(custom_dump_files) if custom_dump_files else []
        # 没有常规exception dump时，作为报错dump替代解析的自定义dump文件；
        # 按常规报错dump的方式解析，产物与元数据不隔离
        self.primary_dump_files = list(primary_dump_files) if primary_dump_files else []
        # 解析自定义dump时为True：其张量产物与原始报错dump隔离，且不并入算子张量列表
        self._custom_dump_mode = False

    def get_input_data(self):
        return self.input_data_list

    def get_output_data(self):
        return self.output_data_list

    def get_workspace_data(self):
        return self.workspace_data_list

    def get_bin_data(self):
        return self.bin_data_list

    def get_dfx_message(self):
        return self.dfx_message

    @staticmethod
    def _register_ext_dtype():
        """
        Import bfloat16ext for its side effect: registering bfloat16 in numpy.
        Any code doing astype("bfloat16") must call this first, otherwise numpy
        raises TypeError: data type 'bfloat16' not understood.
        @return: True when the dtype is available
        """
        try:
            # 仅为触发 numpy dtype 注册（副作用导入），不需要绑定名字
            importlib.import_module("bfloat16ext")
            return True
        except ImportError:
            return False

    @staticmethod
    def _to_numpy_dtype(dtype):
        """
        Convert a dump dtype name to the matching numpy dtype.
        @param dtype: the dtype name, may be None or a dtype numpy does not support
        @return: the numpy dtype, or None when numpy can not represent it
        """
        if not dtype:
            return None
        if dtype in ConstManager.NUMPY_EXT_DTYPES:
            if not DumpDataParser._register_ext_dtype():
                return None
        elif dtype not in ConstManager.NUMPY_NATIVE_DTYPES:
            return None
        try:
            return np.dtype(dtype)
        except TypeError:
            return None

    @staticmethod
    def _check_tensor_data(parse_type, index, array, dtype):
        np_dtype = DumpDataParser._to_numpy_dtype(dtype)
        if np_dtype is None:
            return f"Can not read with dtype {dtype}!\n"
        if array.size == 0:
            return ""
        # bfloat16 has no finfo, check its value range as float32
        data_dtype = np.float32 if dtype == "bfloat16" else np_dtype
        result_info = ""
        if np.isinf(array).any() or np.isnan(array).any():
            result_info = (
                f"{parse_type}[{index}] NaN/INF. Input data invalid. Please check!\n"
            )
            utils.print_error_log(result_info)
        else:
            if data_dtype in (
                np.int16,
                np.int32,
                np.int64,
                np.uint16,
                np.uint32,
                np.uint64,
            ):
                dtype_max = np.iinfo(data_dtype).max
                dtype_min = np.iinfo(data_dtype).min
            elif data_dtype in (np.float16, np.float32, np.float64):
                dtype_max = np.finfo(data_dtype).max
                dtype_min = np.finfo(data_dtype).min
            else:
                return ""
            if (np.max(array) > 0.9 * dtype_max) or (np.min(array) < 0.9 * dtype_min):
                result_info = (
                    f"{parse_type}[{index}] max {np.max(array)} or min {np.min(array)}. "
                    f"Input data maybe invalid. Please check!\n"
                )
                utils.print_error_log(result_info)
        return result_info

    @staticmethod
    def _summary_tensor_without_dtype(tensor_file, dtype):
        result_info = ""
        dtypes = [dtype] if dtype else ConstManager.COMMON_DTYPE
        for dtype in dtypes:
            result_info += " " * 4
            result_info += f"If dtype is {dtype}, summary is: "
            try:
                if dtype == "bfloat16" and not DumpDataParser._register_ext_dtype():
                    result_info += "Can not read with dtype bfloat16: bfloat16ext is not installed!\n"
                    continue
                arr = np.fromfile(tensor_file, dtype=np.dtype(dtype))
                if dtype == "bfloat16":
                    arr = arr.astype(np.float32)
                    if not np.isfinite(arr).all():
                        result_info += "NaN/INF values present. "
                if arr.size == 0:
                    result_info += "Max: N/A, Min: N/A, Mean: N/A, Std: N/A\n"
                else:
                    with np.errstate(invalid="ignore"):
                        mean_val = np.mean(arr, dtype=np.float64)
                        std_val = np.std(arr, dtype=np.float64)
                    result_info += f"Max: {np.max(arr)}, Min: {np.min(arr)}, Mean: {mean_val}, Std: {std_val}\n"
            except (ValueError, TypeError, OSError):
                result_info += f"Can not read with dtype {dtype}!\n"
        return result_info

    @staticmethod
    def _summary_tensor_array(array, dtype):
        """
        Build the summary of an array whose dtype is already known.
        @param array: the typed numpy array
        @param dtype: the dtype name
        @return: the summary text
        """
        result_info = " " * 4 + f"If dtype is {dtype}, summary is: "
        try:
            if array.size == 0:
                return result_info + "Max: N/A, Min: N/A, Mean: N/A, Std: N/A\n"
            # complex data can not be accumulated as float64 without losing the imaginary part
            acc_dtype = np.complex128 if np.iscomplexobj(array) else np.float64
            mean_val = np.mean(array, dtype=acc_dtype)
            std_val = np.std(array, dtype=acc_dtype)
            return result_info + (
                f"Max: {np.max(array)}, Min: {np.min(array)}, "
                f"Mean: {mean_val}, Std: {std_val}\n"
            )
        except (ValueError, TypeError, OSError):
            # only swallow normal errors here, KeyboardInterrupt/SystemExit must propagate
            return result_info + f"Can not read with dtype {dtype}!\n"

    def _is_custom_dump(self, dump_file):
        return (
            dump_file in self.custom_dump_files or dump_file in self.primary_dump_files
        )

    def _is_auxiliary_custom_dump(self, dump_file):
        return (
            dump_file in self.custom_dump_files
            and dump_file not in self.primary_dump_files
        )

    def _save_dfx_message(self, dump_json_data, dump_file):
        # dfx_message是报错dump的头部信息，辅助解析的自定义dump不覆盖它，
        # 否则会把原始dump的解析结论（如地址非法）清空；替代解析时需正常保存
        if self._is_auxiliary_custom_dump(dump_file):
            return
        self.dfx_message = dump_json_data.get("dfx_message", "")
        utils.print_debug_log(f"Dump exception info: {self.dfx_message}")

    def _collect_dtype_get_json_dtypes(self, json_data, json_dtypes):
        """
        collect inputs and outputs dtype
        @param json_data:  json data
        @param json_dtypes:  json inputs and outputs collect data
        """
        for data in json_data:
            if isinstance(data, dict) and ("index" in data) and ("dtype" in data):
                json_dtypes[data.get("index")] = data.get("dtype")
            elif isinstance(data, list):
                self._collect_dtype_get_json_dtypes(data, json_dtypes)

    def _get_json_dtypes(self):
        """
        Obtains the input and output dtypes in the JSON file.
        @param json_path: the dump json
        """
        json_dtypes = {"input": {}, "output": {}}
        if not os.path.exists(self.info.json_file):
            return json_dtypes
        with open(self.info.json_file, encoding="utf-8") as json_file:
            json_data = json.load(json_file)
        inputs_data = json_data.get("supportInfo", {}).get("inputs", [])
        outputs_data = json_data.get("supportInfo", {}).get("outputs", [])
        if inputs_data:
            self._collect_dtype_get_json_dtypes(inputs_data, json_dtypes["input"])
        if outputs_data:
            self._collect_dtype_get_json_dtypes(outputs_data, json_dtypes["output"])
        return json_dtypes

    @staticmethod
    def _get_item_dtype(item, parse_type, json_dtype, index):
        """
        Get the dtype name of one dump item.
        @return: the dtype name, or the raw data_type enum value when it is unknown
        """
        if parse_type == "workspace":
            return "int8"
        data_type = str(item.get("data_type", "0"))
        dtype = ConstManager.DATA_TYPE_TO_DTYPE_MAP.get(data_type)
        # "undefined" carries no dtype, the json dtype is more accurate than it
        if dtype and dtype != "undefined":
            return dtype
        # fall back to the json dtype, else keep the mapped name or the raw enum value
        return json_dtype.get(parse_type, {}).get(index) or dtype or data_type

    @staticmethod
    def _build_typed_array(raw_data, dtype, shape):
        """
        Build the numpy array of the dump data.
        @return: (array, numpy dtype). The numpy dtype is None when the data can only
                 be read as raw bytes, in that case the array is an int8 array.
        """
        array = np.frombuffer(raw_data or b"", dtype=np.int8)
        np_dtype = DumpDataParser._to_numpy_dtype(dtype)
        if np_dtype is None or array.nbytes % np_dtype.itemsize != 0:
            return array, None
        array = array.view(np_dtype)
        if shape is not None and array.size == int(np.prod(shape)):
            array = array.reshape(shape)
        return array, np_dtype

    def _load_name_mapping(self):
        """
        Load the {original name: renamed name} mapping written by the dump framework.
        @return: the mapping, empty when there is no mapping.csv beside the dump files
        """
        return utils.parse_name_mapping_csv(
            os.path.join(self.dump_path, Constant.MAPPING_CSV_FILE)
        )

    @staticmethod
    def _gen_random_numeric_name(file_dir, suffix):
        # 与异常dump框架一致，用随机数字串命名，保留后缀以便下游按扩展名读取
        while True:
            name = str(random.randint(10**15, 10**16 - 1)) + suffix
            if not os.path.exists(os.path.join(file_dir, name)):
                return name

    @staticmethod
    def _record_mapping(file_dir, renamed, original_name):
        # 追加一行 {映射后随机数字串},{映射前文件名} 到同级mapping.csv
        mapping_csv = os.path.join(file_dir, Constant.MAPPING_CSV_FILE)
        with open(mapping_csv, "a", newline="", encoding="utf-8") as csv_file:
            csv.writer(csv_file).writerow([renamed, original_name])

    def _check_file_name_len(self, dst_file_name):
        # NAME_MAX是字节上限，多字节文件名下需按编码后的字节数判断
        if (
            len(os.fsencode(os.path.basename(dst_file_name)))
            <= Constant.MAX_FILE_NAME_LEN
        ):
            return dst_file_name
        file_dir, file_name = os.path.split(dst_file_name)
        _, suffix = os.path.splitext(file_name)
        renamed = self._gen_random_numeric_name(file_dir, suffix)
        self._record_mapping(file_dir, renamed, file_name)
        utils.print_warn_log(
            f"The output file name length {len(os.fsencode(file_name))} bytes "
            f"exceeds the limit {Constant.MAX_FILE_NAME_LEN} bytes, "
            f"rename {file_name} to {renamed}."
        )
        return os.path.join(file_dir, renamed)

    def _build_dst_file_name(self, dump_file_path, parse_type, index, dtype, np_dtype):
        name_parts = [self.info.kernel_name, parse_type, str(index)]
        if dtype:
            name_parts.append(dtype)
        # numpy supported dtype is saved as npy, others keep the raw bin format
        name_parts.append("npy" if np_dtype is not None else "bin")
        return self._check_file_name_len(
            os.path.join(dump_file_path, ".".join(name_parts))
        )

    def _save_array(self, array, dst_file_name, parse_type, np_dtype):
        if np_dtype is not None:
            # the name built by _build_dst_file_name already ends with .npy
            np.save(dst_file_name, array)
        else:
            array.tofile(dst_file_name)
        # 自定义dump的张量仅供展示，不并入原始报错dump的算子张量列表，
        # 避免污染单算子复跑的bin_file_list与_get_sub_ptr的遍历上界
        if self._custom_dump_mode:
            return dst_file_name
        if parse_type == "workspace":
            self.workspace_data_list.append(dst_file_name)
        else:
            self.bin_data_list.append(dst_file_name)
        return dst_file_name

    @staticmethod
    def _get_user_tag(dump_json_data):
        """
        Get the user tag from the op attr of the dump file header.
        @param dump_json_data: the json data of the dump file header
        @return: the user tag, empty when the header carries no user_tag attr
        """
        for attr in dump_json_data.get("attr") or []:
            # 与异常dump框架的SetOpAttr("user_tag", ...)对应
            if (
                isinstance(attr, dict)
                and attr.get("name") == ConstManager.USER_TAG_ATTR_NAME
            ):
                value = attr.get("value")
                if value is None:
                    return ""
                # user tag只作展示信息，剔除会被下游判据匹配的子串（如"data invalid"），
                # 避免污染结论与退出码
                return str(value).replace("data invalid", "data_invalid")
        return ""

    def _parse_one_item(self, item, parse_type, json_dtype, index, dump_file_path):
        dtype = self._get_item_dtype(item, parse_type, json_dtype, index)
        shape = [int(i) for i in item.get("shape", {}).get("dim", [])]
        result_info = (
            f"shape: {tuple(shape)} size: {item.get('size', 0)} "
            f"dtype: {dtype if dtype else 'unknown'}\n"
        )

        # info.json 元数据：张量类型/序号/dtype/shape/size，构建阶段不再回读文件。
        # 序号优先取 dump json 的 arg_index（与 kernel args 对齐），无该字段时退
        # 回 dump 内部序号（多数场景两者一致）。
        arg_index = item.get("arg_index", index)
        try:
            arg_index = int(arg_index)
        except (TypeError, ValueError):
            arg_index = index
        has_declared_shape = item.get("shape") is not None
        array_shape = shape if has_declared_shape else None
        array, np_dtype = self._build_typed_array(item.get("data"), dtype, array_shape)
        if not self._custom_dump_mode:
            try:
                size_value = int(item.get("size", 0))
            except (TypeError, ValueError):
                size_value = item.get("size", 0)
            self.info.dump_tensor_meta.append(
                {
                    "parse_type": parse_type,
                    "index": arg_index,
                    "dtype": dtype,
                    # 未声明 shape 的条目落盘为一维数组，元数据记录实际落盘形状，
                    # 保证与 .npy 一致（此前固定记 []，与落盘 (n,) 口径不符）。
                    "shape": shape if has_declared_shape else list(array.shape),
                    "size": size_value,
                    "file": None,  # 落盘后由 _save_array 回填
                }
            )
        dst_file_name = self._build_dst_file_name(
            dump_file_path, parse_type, index, dtype, np_dtype
        )
        dst_file_name = self._save_array(array, dst_file_name, parse_type, np_dtype)
        if not self._custom_dump_mode:
            # 回填落盘产物路径（自定义dump不记录元数据，也不得污染报错dump的元数据）
            for meta in reversed(self.info.dump_tensor_meta):
                if meta["parse_type"] == parse_type and meta["index"] == arg_index:
                    if meta["file"] is None:
                        meta["file"] = dst_file_name
                    break
        result_info += f"{dst_file_name}\n"

        # info.json 的 data_stats：dtype 确定时仅展示该 dtype 的统计；
        # 不确定时按常见 dtype 逐一猜测（与 info.txt 的多 dtype 摘要口径一致）
        if not self._custom_dump_mode:
            data_stats = self._build_data_stats(dst_file_name, array, dtype, np_dtype)
            for meta in reversed(self.info.dump_tensor_meta):
                if meta["parse_type"] == parse_type and meta["index"] == arg_index:
                    meta["data_stats"] = data_stats
                    break

        if np_dtype is not None:
            result_info += self._check_tensor_data(parse_type, index, array, dtype)
            result_info += self._summary_tensor_array(array, dtype)
        elif self._to_numpy_dtype(dtype) is not None:
            # numpy knows the dtype but the byte count is not aligned to its itemsize,
            # read the raw bin with that dtype as before
            result_info += self._summary_tensor_without_dtype(dst_file_name, dtype)
        else:
            # keep the "Can not read with dtype x" hint carrying the real dtype, users
            # rely on it to know which third party library to install
            if dtype and dtype != "undefined":
                result_info += self._summary_tensor_without_dtype(dst_file_name, dtype)
            # then guess the summary by the common dtypes
            result_info += self._summary_tensor_without_dtype(dst_file_name, None)
        return result_info

    @staticmethod
    def _json_safe_stat(value):
        """统计值 JSON 安全化：complex 与 nan/inf 无法被严格 JSON 序列化，
        统一转字符串占位，避免 data_stats 拖垮整份 info.json 落盘。"""
        if isinstance(value, complex):
            return str(value)
        if isinstance(value, float) and (np.isnan(value) or np.isinf(value)):
            return str(value)
        return value

    # 分块统计 bfloat16 时的单块元素数（float32 临时缓冲上限约 2 MB，避免大张量整表复制）
    _BFLOAT16_STAT_CHUNK_SIZE = 1 << 19

    @classmethod
    def _summary_bfloat16_stats(cls, arr):
        """分块转换 bfloat16 并按并行 Welford 算法合并统计量，避免大张量整表 astype 峰值翻倍。"""
        total = arr.size
        chunk_size = cls._BFLOAT16_STAT_CHUNK_SIZE
        if total <= chunk_size:
            chunk = arr.astype(np.float32)
            return (
                np.max(chunk).item(),
                np.min(chunk).item(),
                np.mean(chunk, dtype=np.float64).item(),
                np.std(chunk, dtype=np.float64).item(),
            )

        if getattr(arr, "ndim", 1) == 1:
            flat = arr
        elif getattr(getattr(arr, "flags", None), "c_contiguous", False):
            flat = arr.reshape(-1)
        else:
            flat = arr.flat

        overall_max = None
        overall_min = None
        count = 0
        mean = 0.0
        m2 = 0.0
        for start in range(0, total, chunk_size):
            chunk = flat[start : start + chunk_size].astype(np.float32)
            chunk_n = chunk.size
            chunk_max = np.max(chunk).item()
            chunk_min = np.min(chunk).item()
            chunk_mean = np.mean(chunk, dtype=np.float64).item()
            chunk_m2 = np.var(chunk, dtype=np.float64).item() * chunk_n
            if count == 0:
                overall_max = chunk_max
                overall_min = chunk_min
                count = chunk_n
                mean = chunk_mean
                m2 = chunk_m2
            else:
                overall_max = float(np.maximum(overall_max, chunk_max))
                overall_min = float(np.minimum(overall_min, chunk_min))
                new_count = count + chunk_n
                if np.isfinite(mean) and np.isfinite(chunk_mean):
                    delta = chunk_mean - mean
                    mean = mean + delta * (chunk_n / new_count)
                    m2 = m2 + chunk_m2 + delta * delta * (count * chunk_n / new_count)
                else:
                    mean = float(
                        np.float64(mean) * (count / new_count)
                        + np.float64(chunk_mean) * (chunk_n / new_count)
                    )
                    m2 = float("nan")
                count = new_count
        return overall_max, overall_min, mean, float(np.sqrt(m2 / count))

    @staticmethod
    def _summary_stat_entry(dtype, arr):
        """单 dtype 的 max/min/mean/std 统计，读取失败返回 None。"""
        try:
            if arr.size == 0:
                return {
                    "Possible_dtype": dtype,
                    "summary": {
                        "max": "N/A",
                        "min": "N/A",
                        "mean": "N/A",
                        "std": "N/A",
                    },
                }
            if dtype == "bfloat16" and arr.dtype != np.float32:
                max_val, min_val, mean_val, std_val = (
                    DumpDataParser._summary_bfloat16_stats(arr)
                )
            else:
                acc_dtype = np.complex128 if np.iscomplexobj(arr) else np.float64
                max_val = np.max(arr).item()
                min_val = np.min(arr).item()
                mean_val = np.mean(arr, dtype=acc_dtype).item()
                std_val = np.std(arr, dtype=acc_dtype).item()
            return {
                "Possible_dtype": dtype,
                "summary": {
                    key: DumpDataParser._json_safe_stat(val)
                    for key, val in (
                        ("max", max_val),
                        ("min", min_val),
                        ("mean", mean_val),
                        ("std", std_val),
                    )
                },
            }
        except (ValueError, TypeError, OSError):
            return None

    def _build_data_stats(self, tensor_file, array, dtype, np_dtype):
        """info.json 的 data_stats 列表。

        dtype 确定（numpy 可读）时仅返回该 dtype 的统计；不确定时按
        COMMON_DTYPE 逐一从落盘文件回读猜测。读取失败返回 []。
        """
        stats = []
        if np_dtype is not None:
            entry = self._summary_stat_entry(dtype, array)
            return [entry] if entry else []
        # dtype 未知：从文件按常见 dtype 回读
        for guess in ConstManager.COMMON_DTYPE:
            try:
                if guess == "bfloat16":
                    if not DumpDataParser._register_ext_dtype():
                        continue
                    arr = np.fromfile(tensor_file, dtype=np.dtype("bfloat16"))
                else:
                    arr = np.fromfile(tensor_file, dtype=np.dtype(guess))
            except (ValueError, TypeError, OSError):
                continue
            entry = self._summary_stat_entry(guess, arr)
            if entry:
                stats.append(entry)
        return stats

    def _save_data_to_bin_file(self, dump_json_data, parse_type, json_dtype, dump_file):
        dump_file_path, dump_file_name = os.path.split(dump_file)
        self._custom_dump_mode = self._is_auxiliary_custom_dump(dump_file)
        if self._custom_dump_mode:
            # 自定义dump与原始报错dump输出到不同子目录，
            # 避免同名张量产物（kernel.input.0.dtype.npy）相互覆盖
            dump_file_path = os.path.join(
                self.output_path or dump_file_path, Constant.CUSTOM_DUMP_DIR
            )
            os.makedirs(dump_file_path, exist_ok=True)
        else:
            dump_file_path = self.output_path or dump_file_path
        items = dump_json_data.get(parse_type)
        if not items:
            utils.print_warn_log(f"There is no {parse_type} in {dump_file_name}.")
            return ""

        if not self.info.kernel_name:
            self.info.kernel_name = dump_file_name
        # "space" is dumped as the workspace of the kernel
        parse_type = "workspace" if parse_type == "space" else parse_type

        result_info_list = []
        for index, item in enumerate(items):
            try:
                result_info_list.append(
                    self._parse_one_item(
                        item, parse_type, json_dtype, index, dump_file_path
                    )
                )
            except (TypeError, ValueError, IOError, OSError, MemoryError) as error:
                utils.print_error_log(
                    f'Failed to parse the data of {parse_type}:{index} of "{dump_file}". {error}'
                )
                raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)
        return "".join(result_info_list)

    def convert_bin_file_to_npy(self):
        result_info = ""
        if not self.dest_dtype:
            result_info += "Need to specify the dtype when convert a bin file."
            utils.print_error_log(result_info)
            return result_info

        if self.dest_dtype not in ConstManager.VALID_DTYPES:
            result_info += f"Invalid dest_dtype: {self.dest_dtype}, valid types are {ConstManager.VALID_DTYPES}"
            utils.print_error_log(result_info)
            return result_info

        self.dump_path = os.path.abspath(self.dump_path)
        dump_file_dir, dump_file_name = os.path.split(self.dump_path)
        file_base_name = os.path.splitext(dump_file_name)[0]
        # dtype 名称存在前缀关系（如 hifloat4 是 hifloat4_scale 的前缀），
        # 按最长优先匹配，避免短前缀抢先命中导致原 dtype 判断错误。
        dtype_order = sorted(ConstManager.VALID_DTYPES, key=len, reverse=True)
        original_dtype = None
        for dtype in dtype_order:
            if f".{dtype}" in file_base_name:
                original_dtype = dtype
                break

        if original_dtype and original_dtype != self.dest_dtype:
            result_info += (
                f"Warning: Original bin file dtype {original_dtype} is different from dest_dtype {self.dest_dtype}. "
                f"Will process with dest_dtype {self.dest_dtype} as specified."
            )
            utils.print_warn_log(result_info)

        output_dir = self.output_path or dump_file_dir
        os.makedirs(output_dir, exist_ok=True)

        # 只剥离命中的那一个 dtype（最长优先），且只剥离一次，避免残留多余后缀。
        for dtype in dtype_order:
            if f".{dtype}" in file_base_name:
                file_base_name = file_base_name.replace(f".{dtype}", "", 1)
                break
        npy_file_name = f"{file_base_name}.{self.dest_dtype}.npy"
        npy_file_path = os.path.join(output_dir, npy_file_name)

        if self.dest_dtype == "bfloat16" and not DumpDataParser._register_ext_dtype():
            # np.dtype("bfloat16") 依赖 bfloat16ext 注册该 dtype，未注册会抛 TypeError。
            # 本路径（-d xxx.bin -dtype bfloat16）不经过 _to_numpy_dtype，须自行注册。
            utils.print_error_log(
                "Can not convert to bfloat16: the bfloat16ext module is not installed."
            )
            raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)

        try:
            array = np.fromfile(self.dump_path, dtype=np.dtype(self.dest_dtype))

            np.save(npy_file_path, array)
            utils.print_info_log(
                f"Successfully converted bin file {self.dump_path} to npy file {npy_file_path}"
            )
            self.bin_data_list.append(npy_file_path)

        except Exception as e:
            utils.print_error_log(
                f"Failed to convert bin file {self.dump_path} "
                f"to npy file {npy_file_path}: {str(e)}"
            )
            raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)
        return result_info

    def parse_dump_data(self, dump_file):
        """
        Function Description: convert dump data to numpy and bin file
        @param dump_file: the dump file
        """
        result_info = ""
        try:
            current_dir = os.path.abspath(os.path.dirname(__file__))
            compare_dir = os.path.join(
                current_dir, "..", "..", "operator_cmp", "compare"
            )
            sys.path.append(compare_dir)
            big_dump_data_parser = BigDumpDataParser(dump_file)
            dump_json_data = big_dump_data_parser.parse()
            if not self._is_auxiliary_custom_dump(dump_file):
                self.info.tiling_data_bytes = big_dump_data_parser.tiling_data
            json_dtype = self._get_json_dtypes()
            # 2. parse dump data
            for parse_type in self.parse_types:
                result_info += self._save_data_to_bin_file(
                    dump_json_data, parse_type, json_dtype, dump_file
                )
            self._save_dfx_message(dump_json_data, dump_file)
            # user tag是op级属性，每个dump文件在解析结果最前面输出一行，无该属性时不占位
            user_tag = self._get_user_tag(dump_json_data)
            if user_tag:
                result_info = f"user tag: {user_tag}\n" + result_info
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            IndexError,
            RuntimeError,
            utils.AicErrException,
        ) as e:
            utils.print_debug_log(traceback.format_exc())
            utils.print_error_log(
                f"Failed to parse the data of dump file: {dump_file}, Error Detail: {e}."
            )
        return result_info

    def parse(self):
        """
        Function Description: dump data parse.
        """
        # get parse data list
        if os.path.isfile(self.dump_path):
            if self.dump_path.endswith(".npy"):
                utils.print_error_log(
                    f"The dump file {self.dump_path} cannot be an npy file."
                )
                return
            elif self.dump_path.endswith(".bin"):
                self.info.dump_info = self.convert_bin_file_to_npy()
                return
            elif self.dest_dtype:
                utils.print_error_log(
                    "Invalid parameter: dest_dtype is only valid for bin file conversion."
                )
                return
            else:
                match_dump_list = [self.dump_path]
        else:
            match_dump_list = []
            match_name = self.info.node_name
            name_mapping = self._load_name_mapping()
            if name_mapping:
                # 超长场景下落盘文件已被重命名，按原始data_name反查随机数字串
                match_name = name_mapping.get(
                    self.info.data_name or self.info.node_name, match_name
                )
            for top, _, files in os.walk(self.dump_path):
                for name in files:
                    if name == Constant.MAPPING_CSV_FILE:
                        continue
                    if match_name in name:
                        full_path = os.path.join(top, name)
                        if (
                            _CUSTOM_DUMP_FILE_RE.search(name)
                            and full_path not in self.custom_dump_files
                            and full_path not in self.primary_dump_files
                        ):
                            # 未被日志登记进custom_dump_files的自定义dump不作为报错
                            # dump解析，避免被walk按算子名命中后误当普通dump
                            continue
                        match_dump_list.append(full_path)
            # 用户自定义dump文件名可能不含算子名，按日志精确指定路径追加解析；
            # 文件不存在或已在walk命中时跳过，避免重复解析
            for custom_file in self.primary_dump_files + self.custom_dump_files:
                if os.path.isfile(custom_file) and custom_file not in match_dump_list:
                    match_dump_list.append(custom_file)

        # parse data
        result_info_list = []
        dump_file = None
        for dump_file in match_dump_list:
            if isinstance(dump_file, str) and (
                dump_file.endswith(".npy") or dump_file.endswith(".bin")
            ):
                continue
            if result_info_list:
                result_info_list.append("\n")
            if self._is_custom_dump(dump_file):
                # 标注该块来自用户自定义dump，与原始报错dump区分
                result_info_list.append("Custom dump file:\n")
            result_info_list.extend(
                [
                    f"Original file: {dump_file}\n",
                    "after convert:\n",
                    self.parse_dump_data(dump_file),
                ]
            )
        result_info = "".join(result_info_list)
        if len(match_dump_list) == 0:
            utils.print_warn_log(
                f'There is no dump file for "{self.info.node_name}". Please check the dump path.'
            )
        if result_info_list and result_info_list[-1]:
            dump_file_path, _ = os.path.split(dump_file)
            utils.print_info_log(
                f"Parse dump file finished, result path is: {self.output_path or os.path.abspath(dump_file_path)}"
            )
        self.info.dump_file = match_dump_list
        self.info.dump_info = result_info


class BigDumpDataParser:
    """
    The class for big dump data parser
    """

    def __init__(self: any, dump_file_path: str) -> None:
        self.dump_file_path = dump_file_path
        self.file_size = 0
        self.header_length = 0
        self.tiling_data = None
        self.parse_dump_so = "libascend_dump_parser.so"
        self.dump_json_data = {}
        self.data_types = ["input", "output", "buffer", "space"]

    def parse(self: any):
        """
        Parse the dump file path by big dump data format
        :return: DumpData
        :exception when read or parse file error
        """
        self.check_argument_valid()
        try:
            self._parse_dump_to_json()
            with open(self.dump_file_path, "rb") as dump_file:
                # read header length
                self._read_header_length(dump_file)
                self._parse_binary_to_json_data(dump_file)
                return self.dump_json_data
        except utils.AicErrException:
            # 内层已定位到具体原因（数据校验失败等），保持原错误码，
            # 不得被重新包装成含混的"读文件失败"
            raise
        except (OSError, IOError) as io_error:
            utils.print_error_log(
                "Failed to read the dump file %s. %s"
                % (self.dump_file_path, str(io_error))
            )
            raise utils.AicErrException(
                Constant.MS_AICERR_OPEN_FILE_ERROR
            ) from io_error

    def check_argument_valid(self: any) -> None:
        """
        check argument valid
        :exception when invalid
        """
        utils.check_path_valid(self.dump_file_path, False)
        # get file size
        try:
            self.file_size = os.path.getsize(self.dump_file_path)
        except (OSError, IOError) as error:
            utils.print_error_log(
                f"get the size of dump file {self.dump_file_path} failed, error msg: {error}."
            )
            raise utils.AicErrException(
                Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR
            ) from error
        if self.file_size <= ConstManager.UINT64_SIZE:
            utils.print_warn_log(
                "The size of %s must be greater than %d bytes, but the file size"
                " is %d bytes. Please check the dump file."
                % (self.dump_file_path, ConstManager.UINT64_SIZE, self.file_size)
            )
            raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)
        if self.file_size > ConstManager.ONE_GB:
            utils.print_warn_log(
                "The size (%d bytes) of %s exceeds 1GB, it may take more time to run, please wait."
                % (self.file_size, self.dump_file_path)
            )

    def _parse_dump_to_json(self):
        # read header length
        path_dir, file_name = os.path.split(os.path.abspath(self.dump_file_path))
        json_file = os.path.join(path_dir, file_name + ".json")
        try:
            with open(self.dump_file_path, "rb") as dump_file:
                binary_data = dump_file.read()
        except (FileNotFoundError, PermissionError) as error:
            utils.print_error_log(str(error))
            raise utils.AicErrException(Constant.MS_AICERR_OPEN_FILE_ERROR)
        try:
            dump_parse_cdll = ctypes.CDLL(self.parse_dump_so)
        except (OSError, IOError) as error:
            utils.print_error_log(
                f"Failed to load the dump parser library {self.parse_dump_so}. "
                f"Please check that it is in LD_LIBRARY_PATH. {error}"
            )
            raise utils.AicErrException(Constant.MS_AICERR_CONNECT_ERROR)
        data_ptr = ctypes.c_char_p(binary_data)
        res = dump_parse_cdll.ParseDumpProtoToJson(
            data_ptr, ctypes.c_size_t(len(binary_data)), json_file.encode("utf-8")
        )
        if res != 0 or not os.path.isfile(json_file):
            # The parser library reports the failure reason instead of printing
            # it by itself: it is logged here, next to the dump file, through
            # the unified log interface. An older library has no such interface.
            error_detail = ""
            get_error_msg = getattr(dump_parse_cdll, "GetLastParseErrorMsg", None)
            if get_error_msg is not None:
                get_error_msg.restype = ctypes.c_char_p
                error_detail = (get_error_msg() or b"").decode(
                    "utf-8", errors="replace"
                )
            utils.print_error_log(
                f"Failed to parse the dump proto of {self.dump_file_path} "
                f"with {self.parse_dump_so} "
                f"(return code: {res}). "
                + (f"Error detail: {error_detail}. " if error_detail else "")
                + "The dump file may be corrupted; please check it or update CANN."
            )
            raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)
        try:
            with open(json_file, "r", encoding="utf-8") as load_f:
                self.dump_json_data = json.load(load_f)
        except (FileNotFoundError, json.JSONDecodeError, PermissionError) as error:
            utils.print_error_log(str(error))
            raise utils.AicErrException(Constant.MS_AICERR_OPEN_FILE_ERROR)
        #  remove json file
        os.remove(json_file)

    def _parse_binary_to_json_data(self, dump_file: BinaryIO):
        used_size = self.header_length + ConstManager.UINT64_SIZE
        for data_type in self.data_types:
            for item in self.dump_json_data.get(data_type, []):
                size = int(item.get("size", 0))
                used_size += size
                if used_size > self.file_size:
                    utils.print_error_log(
                        f"The size of {self.dump_file_path} is invalid, "
                        f"used_size {used_size} bytes exceeds "
                        f"file_size {self.file_size} bytes, "
                        "used_size must be less than or equal to file_size. "
                        "Please check the dump file."
                    )
                    raise utils.AicErrException(
                        Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR
                    )
                item["data"] = dump_file.read(size)
                if (
                    data_type == "input"
                    and int(item.get("input_type", 0)) == Constant.TILING_TYPE
                ):
                    self.tiling_data = item["data"]

    def _read_header_length(self: any, dump_file: BinaryIO) -> None:
        # read header length
        header_length = dump_file.read(ConstManager.UINT64_SIZE)
        self.header_length = struct.unpack(ConstManager.UINT64_FMT, header_length)[0]
        # check header_length <= file_size - 8
        if self.header_length > self.file_size - ConstManager.UINT64_SIZE:
            utils.print_warn_log(
                "The header content size (%d bytes) of %s must be less than"
                " or equal to %d bytes (file size) - %d bytes (header length)."
                " Please check the dump file."
                % (
                    self.header_length,
                    self.dump_file_path,
                    self.file_size,
                    ConstManager.UINT64_SIZE,
                )
            )
            raise utils.AicErrException(Constant.MS_AICERR_INVALID_DUMP_DATA_ERROR)
        dump_file.read(self.header_length)
