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
runtime api module
"""

import os
import time
import math
import ctypes
import secrets
from typing import Dict, List, Optional, Union
from ms_interface.single_op_test_frame.utils import file_util
from ms_interface.single_op_test_frame.common import logger
from ms_interface import utils
from . import rts_info

# 无法映射到 rts_info.RT_ERROR_CODE_DICT 的错误码时返回的占位名。
INVALID_VALUE = "INVALID_VALUE"
DEFAULT_RUNTIME_SO_PATH = "/usr/local/Ascend/latest/runtime/lib64/libruntime.so"
UINT32_MAX = 0xFFFFFFFF
UINT64_MAX = (1 << 64) - 1


# 'pylint: disable=too-few-public-methods,too-many-instance-attributes
# 'pylint: disable=invalid-name,unused-variable,no-self-use
# 'pylint: disable=too-many-arguments,too-many-public-methods
class rtDevBinary_t(ctypes.Structure):
    """
    Class rtDevBinary_t
    """

    _fields_ = [
        ("magic", ctypes.c_uint32),
        ("version", ctypes.c_uint32),
        ("data", ctypes.c_char_p),
        ("length", ctypes.c_uint64),
    ]


class rtProfDataInfo_t(ctypes.Structure):
    """
    Class rtProfDataInfo_t
    """

    ONLINE_PROF_MAX_PMU_NUM = 8
    _fields_ = [
        ("stubfunc", ctypes.c_void_p),
        ("blockDim", ctypes.c_uint32),
        ("args", ctypes.c_void_p),
        ("argsSize", ctypes.c_uint32),
        ("smDesc", ctypes.c_void_p),
        ("stream", ctypes.c_uint64),
        ("totalcycle", ctypes.c_uint64),
        ("ovcycle", ctypes.c_uint64),
        ("pmu_cnt", ctypes.c_uint64 * ONLINE_PROF_MAX_PMU_NUM),
    ]


_MODEL_SO_LIST = {
    "pv": (
        "lib_pvmodel.so",
        "libtsch.so",
        "libnpu_drv_pvmodel.so",
        "libruntime_cmodel.so",
    ),
    "ca": (
        "libcamodel.so",
        "libtsch_camodel.so",
        "libnpu_drv_camodel.so",
        "libruntime_camodel.so",
    ),
    "tm": (
        "libpem_davinci.so",
        "libtsch.so",
        "libnpu_drv_pvmodel.so",
        "libruntime_cmodel.so",
    ),
    "esl": ("libnpu_drv_camodel.so", "libruntime_camodel.so"),
}


class AscendRTSApi:
    """
    Class AscendRTSApi
    """

    def __init__(
        self,
        simulator_mode: str = None,
        soc_version: str = None,
        simulator_lib_path: str = None,
        simulator_dump_path: str = "./model",
    ):
        """
        call rts by this api
        if simulator mode is None, will call real ascend device
        simulator can be "ca/pv/tm"

        Parameters
        ----------
        simulator_mode : str, option
            can be None/pv/ca/tm
        soc_version : str, option
            soc version like Ascend910, Ascend310
        simulator_lib_path : str, option
            simulator library path, usually is /usr/local/Ascend/toolkit/tools/simulator
        simulator_dump_path : str, option
            simulator dump path, where to save simulator dump data
        """

        logger.log_info("Load RTS shared library...")
        self.rtsdll = None
        self._simulator_mode = simulator_mode
        self._simulator_dlls = []
        self._saved_env: Optional[Dict[str, Optional[str]]] = None
        if simulator_mode is None:
            self._load_runtime_so()
        else:
            self._load_simulator_so(
                simulator_mode, soc_version, simulator_lib_path, simulator_dump_path
            )
        self.device_id = None
        self.context = None
        self.camodel = simulator_mode == "ca"
        self.kernel_binary_storage = {}
        self.kernel_name_storage = {}
        self.context_storage = []
        self.update_op_system_run_cfg_callback = None

    @staticmethod
    def _split_env_paths(env_value: str) -> List[str]:
        return [entry for entry in env_value.split(":") if entry]

    @staticmethod
    def _restore_env_snapshot(env_snapshot: Dict[str, Optional[str]]) -> None:
        for env_key, original_value in env_snapshot.items():
            if original_value is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = original_value

    @staticmethod
    def _apply_simulator_env(
        addition_ld_lib_paths: str, simulator_dump_path: str
    ) -> None:
        existing_ld_path = os.environ.get("LD_LIBRARY_PATH", "")
        parts = [part for part in (existing_ld_path, addition_ld_lib_paths) if part]
        os.environ["LD_LIBRARY_PATH"] = ":".join(parts)
        os.environ["CAMODEL_LOG_PATH"] = simulator_dump_path

    def _clear_env(self) -> None:
        saved_env = self._saved_env
        if saved_env is None:
            return
        self._restore_env_snapshot(saved_env)
        self._saved_env = None

    @classmethod
    def _find_runtime_so(cls) -> Optional[str]:
        ld_entries = cls._split_env_paths(os.environ.get("LD_LIBRARY_PATH", ""))
        for ld_lib_path in ld_entries:
            runtime_so_path_tmp = os.path.join(ld_lib_path, "libruntime.so")
            if os.path.exists(runtime_so_path_tmp):
                return runtime_so_path_tmp
        if os.path.exists(DEFAULT_RUNTIME_SO_PATH):
            return DEFAULT_RUNTIME_SO_PATH
        return None

    def _load_runtime_so(self):
        rts_so_path = self._find_runtime_so()
        if not rts_so_path:
            if not self._split_env_paths(os.environ.get("LD_LIBRARY_PATH", "")):
                raise RuntimeError("LD_LIBRARY_PATH is empty can't find runtime.so")
            raise RuntimeError(
                "Not found libruntime.so, please check your LD_LIBRARY_PATH"
            )
        logger.log_info("find runtime so path is: %s" % rts_so_path)
        self.rtsdll = ctypes.CDLL(rts_so_path)

    def _init_simulator_so_path(self, simulator_mode, soc_version, simulator_lib_path):
        simulator_lib_realpath = os.path.realpath(simulator_lib_path)
        simulator_lib_dir = os.path.join(simulator_lib_realpath, soc_version, "lib")
        if not os.path.exists(simulator_lib_dir):
            raise RuntimeError(
                "Simulator lib path([simulator_lib_path]/[soc_version]/lib) is not exist, path: %s."
                % simulator_lib_dir
            )

        so_full_path_list = [
            self._simulator_library_path(simulator_lib_dir, name)
            for name in _MODEL_SO_LIST[simulator_mode]
        ]
        common_data_path = os.path.join(simulator_lib_realpath, "common", "data")
        if not os.path.exists(common_data_path):
            raise RuntimeError(
                "Simulator common data path is not exist, path: %s" % common_data_path
            )
        addition_ld_lib_path = simulator_lib_dir + ":" + common_data_path
        return so_full_path_list, addition_ld_lib_path

    @staticmethod
    def _simulator_library_path(directory: str, name: str) -> str:
        so_path = os.path.join(directory, name)
        if not os.path.exists(so_path):
            raise RuntimeError("Simulator library not found: %s" % so_path)
        return so_path

    @staticmethod
    def _load_single_cdll(so_path: str):
        try:
            return ctypes.CDLL(so_path, mode=ctypes.RTLD_GLOBAL)
        except OSError as cdll_err:
            raise RuntimeError("CDLL so failed, so_path: %s" % so_path) from cdll_err

    def _load_simulator_dll_list(self, so_path_list: List[str]):
        for so_path in so_path_list[:-1]:
            self._simulator_dlls.append(self._load_single_cdll(so_path))
        self.rtsdll = self._load_single_cdll(so_path_list[-1])

    def _dll_simulator_so(
        self, so_path_list, addition_ld_lib_paths, simulator_dump_path
    ):
        if not so_path_list:
            raise ValueError("Simulator shared library list cannot be empty")
        env_snapshot = {
            "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH"),
            "CAMODEL_LOG_PATH": os.environ.get("CAMODEL_LOG_PATH"),
        }
        try:
            self._apply_simulator_env(addition_ld_lib_paths, simulator_dump_path)
            self._load_simulator_dll_list(so_path_list)
        except BaseException:
            self._restore_env_snapshot(env_snapshot)
            raise
        if self._saved_env is None:
            self._saved_env = env_snapshot

    def _load_simulator_so(
        self,
        simulator_mode: str = None,
        soc_version: str = None,
        simulator_lib_path: str = None,
        simulator_dump_path: str = "./model",
    ):
        logger.log_info("Start loading ascend simulator")
        if not isinstance(simulator_mode, str):
            raise TypeError(
                "simulator_mode need to be a str, actual is: %s."
                % str(type(simulator_mode))
            )
        if simulator_mode not in _MODEL_SO_LIST.keys():
            raise ValueError(
                "simulator_mode need to be %s, actual is %s"
                % ("/".join(_MODEL_SO_LIST.keys()), simulator_mode)
            )
        simulator_dump_path = os.path.realpath(simulator_dump_path)
        if not os.path.exists(simulator_dump_path):
            raise RuntimeError("simulator_dump_path is not exist.")

        so_path_list, addition_ld_paths = self._init_simulator_so_path(
            simulator_mode, soc_version, simulator_lib_path
        )
        self._dll_simulator_so(so_path_list, addition_ld_paths, simulator_dump_path)
        logger.log_info("Load ascend simulator success.")

    def set_device(self, device_id: int) -> None:
        """
        Set device_id for current thread

        Parameters
        ----------
        device_id : int
            device id you want to switch to

        Returns
        -------
        None

        """
        self.rtsdll.rtSetDevice.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtSetDevice(device_id)
        self.parse_error(rt_error, "rtSetDevice")
        self.device_id = device_id

    def get_device_info(self, device_id: int, module_type: str, info_type: str):
        """
        get device info
        """
        c_info = (ctypes.c_int64 * 8)()
        module_type = rts_info.RT_MODULE_TYPE[module_type]
        info_type = rts_info.RT_INFO_TYPE[info_type]
        self.rtsdll.rtGetDeviceInfo.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtGetDeviceInfo(
            ctypes.c_uint32(device_id),
            ctypes.c_int32(module_type),
            ctypes.c_int32(info_type),
            c_info,
        )
        self.parse_error(rt_error, "rtGetDeviceInfo")
        result = int(c_info[0])
        if info_type == rts_info.RT_INFO_TYPE["INFO_TYPE_ENV"]:
            info_dict = {0: "FPGA", 1: "EMU", 2: "ESL", 3: "ASIC"}
            if result in info_dict:
                return info_dict[result]
        return result

    @staticmethod
    def _context_addr(c_context: Optional[ctypes.c_void_p]) -> Optional[int]:
        return c_context.value if isinstance(c_context, ctypes.c_void_p) else None

    def _find_stored_context(
        self, c_context: Optional[ctypes.c_void_p]
    ) -> Optional[ctypes.c_void_p]:
        if c_context is None:
            return None
        for stored_ctx in self.context_storage:
            if self._is_same_context(stored_ctx, c_context):
                return stored_ctx
        return None

    @classmethod
    def _is_same_context(
        cls, left_ctx: Optional[ctypes.c_void_p], right_ctx: Optional[ctypes.c_void_p]
    ) -> bool:
        if left_ctx is right_ctx:
            return True
        left_addr = cls._context_addr(left_ctx)
        return left_addr is not None and left_addr == cls._context_addr(right_ctx)

    def create_context(self, context_mode: str) -> ctypes.c_void_p:
        """
        Create a context and bind it with current thread

        Parameters
        ----------
        context_mode: str
            check runtime.rts_info for available context mode

        Returns
        -------
        ctypes.c_void_p
        """
        c_context = ctypes.c_void_p()
        c_context_p = ctypes.c_void_p(ctypes.addressof(c_context))
        self.rtsdll.rtCtxCreate.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtCtxCreate(
            c_context_p,
            ctypes.c_uint32(rts_info.RT_CONTEXT_MODE[context_mode]),
            ctypes.c_int32(self.device_id),
        )
        self._check_rt_error(rt_error, "rtCtxCreate")
        self.context = c_context
        self.context_storage.append(c_context)
        return c_context

    def destroy_context(self, c_context: ctypes.c_void_p = None) -> None:
        """
        Destroy context, if c_context is None will destroy self.context

        Parameters
        ----------
        c_context : ctypes.c_void_p, optional
            c_context which you want to destroy, can be None

        Returns
        -------
        None
        """
        target_context = self.context if c_context is None else c_context
        stored_context = self._find_stored_context(target_context)
        if stored_context is None:
            raise ValueError(
                "Input context does not exist in current interface's context storage"
            )
        self.rtsdll.rtCtxDestroy.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtCtxDestroy(stored_context)
        self._check_rt_error(rt_error, "rtCtxDestroy")
        self.context_storage.remove(stored_context)
        if self._is_same_context(self.context, stored_context):
            self.context = None

    def set_context(self, c_context: ctypes.c_void_p):
        """
        Bind context to current thread

        Parameters
        ----------
        c_context: ctypes.c_void_p
            context pointer

        Returns
        -------
        None
        """
        stored_context = self._find_stored_context(c_context)
        if stored_context is None:
            raise ValueError(
                "Input context does not exist in current interface's context storage"
            )
        self.rtsdll.rtCtxSetCurrent.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtCtxSetCurrent(stored_context)
        self._check_rt_error(rt_error, "rtCtxSetCurrent")
        self.context = stored_context

    def create_stream(self, priority: int = 0) -> ctypes.c_void_p:
        """
        Create a new stream on current thread

        Parameters
        ----------
        priority: int, optional
            stream's priority

        Returns
        -------
        stream pointer: ctypes.c_void_p
        """
        c_stream = ctypes.c_void_p()
        c_stream_p = ctypes.c_void_p(ctypes.addressof(c_stream))
        self.rtsdll.rtStreamCreate.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtStreamCreate(c_stream_p, priority)
        self.parse_error(rt_error, "rtStreamCreate")
        return c_stream

    def destroy_stream(self, stream: ctypes.c_void_p):
        """
        destroy stream

        Parameters
        ----------
        stream: ctypes.c_void_p
            stream pointer

        Returns
        -------
        None
        """
        self.rtsdll.rtStreamDestroy.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtStreamDestroy(stream)
        self.parse_error(rt_error, "rtStreamDestroy")

    def _registered_binary_key(
        self, rts_binary_handle: ctypes.c_void_p
    ) -> Optional[int]:
        if not isinstance(rts_binary_handle, ctypes.c_void_p):
            raise ValueError(
                "Input binary handle must be a ctypes.c_void_p, got %s"
                % type(rts_binary_handle)
            )
        handle_key = rts_binary_handle.value
        if handle_key not in self.kernel_binary_storage:
            raise ValueError(
                "Input binary handle does not exist in current interface's "
                "kernel binary storage"
            )
        return handle_key

    def register_device_binary_kernel(
        self, kernel_path: str, magic="RT_DEV_BINARY_MAGIC_ELF"
    ):
        """
        Register device kernel on current thread

        Parameters
        ----------
        kernel_path: str
            path to device kernel binary
        magic: str
            kernel magic, see kernel.json after compile op

        Returns
        -------
        rts_binary_handle : a void pointer
        """
        if not magic:
            magic = "RT_DEV_BINARY_MAGIC_ELF"
        kernel = file_util.read_file(kernel_path)
        c_kernel_p = ctypes.c_char_p(kernel)
        rts_device_binary = rtDevBinary_t(
            data=c_kernel_p,
            length=ctypes.c_uint64(len(kernel)),
            version=ctypes.c_uint32(0),
            magic=ctypes.c_uint32(rts_info.MAGIC_MAP[magic]),
        )
        rts_binary_handle = ctypes.c_void_p()
        self.rtsdll.rtDevBinaryRegister.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtDevBinaryRegister(
            ctypes.c_void_p(ctypes.addressof(rts_device_binary)),
            ctypes.c_void_p(ctypes.addressof(rts_binary_handle)),
        )
        self._check_rt_error(rt_error, "rtDevBinaryRegister")
        self.kernel_binary_storage[rts_binary_handle.value] = kernel
        return rts_binary_handle

    def unregister_device_binary_kernel(self, rts_binary_handle: ctypes.c_void_p):
        """
        UnRegister device kernel on current thread

        Parameters
        ----------
        rts_binary_handle: ctypes.c_void_p,
            binary handle pointer

        Returns
        -------
        None
        """
        handle_key = self._registered_binary_key(rts_binary_handle)
        self.rtsdll.rtDevBinaryUnRegister.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtDevBinaryUnRegister(rts_binary_handle)
        self._raise_for_rt_error(rt_error, "rtDevBinaryUnRegister")
        del self.kernel_binary_storage[handle_key]
        self.kernel_name_storage.pop(handle_key, None)

    def register_function(
        self, rts_binary_handle: ctypes.c_void_p, kernel_name: str, func_mode: int
    ) -> ctypes.c_char_p:
        """
        Register function

        Parameters
        ----------
        rts_binary_handle:  ctypes.c_void_p
            rts_binary_handle pointer
        kernel_name: str
            kernel_name str
        func_mode: int
            function mode

        Returns
        -------
        function pointer
        """
        handle_key = self._registered_binary_key(rts_binary_handle)
        kernel_name_bytes = kernel_name.encode("UTF-8")
        c_kernel_name_p = ctypes.c_char_p(kernel_name_bytes)
        c_func_mode = ctypes.c_uint32(func_mode)
        self.rtsdll.rtFunctionRegister.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtFunctionRegister(
            rts_binary_handle,
            c_kernel_name_p,
            c_kernel_name_p,
            c_kernel_name_p,
            c_func_mode,
        )
        self._check_rt_error(
            rt_error, "rtFunctionRegister", ", kernel_name is: %s" % kernel_name
        )
        self.kernel_name_storage.setdefault(handle_key, []).append(c_kernel_name_p)
        return c_kernel_name_p

    def copy_bin_file_to_hbm(self, bin_path: str) -> ctypes.c_void_p:
        """
        Copy bin file to hbm

        Parameters
        ----------
        bin_path: str
            path to bin file

        Returns
        -------
        hbm buffer pointer
        """
        data = file_util.read_file(bin_path, 34359738368)
        return self.copy_bin_to_hbm(data)

    def _free_memory(self, rt_api_name: str, c_memory_p: ctypes.c_void_p) -> int:
        free_fn = getattr(self.rtsdll, rt_api_name)
        free_fn.restype = ctypes.c_uint64
        return self._normalize_rt_error(free_fn(c_memory_p))

    def _safe_free(
        self, rt_api_name: str, c_memory_p: ctypes.c_void_p, operation: str
    ) -> None:
        try:
            rt_error = self._free_memory(rt_api_name, c_memory_p)
        except Exception as free_err:
            detail = f"{type(free_err).__name__}: {free_err}"
        else:
            if not rt_error:
                return
            detail = f"rt_error={rt_error:#x}"
        utils.print_warn_log(
            f"Memory cleanup failed in {operation} ({rt_api_name}): {detail}"
        )

    def copy_bin_to_hbm(self, data: bytes) -> ctypes.c_void_p:
        """
        Copy bin data to hbm

        Parameters
        ----------
        data: bytes
            binary data

        Returns
        -------
        hbm buffer pointer

        """
        if not isinstance(data, bytes):
            raise TypeError(
                "Copy binary to hbm supports bytes only, receive %s" % str(type(data))
            )

        real_mem_len = int(math.ceil(len(data) / 32) * 32 + 32)
        pad_len = real_mem_len - len(data)
        random_bytes = secrets.token_bytes(pad_len)
        data = data + random_bytes
        try:
            c_memory_p = self.malloc(real_mem_len, "RT_MEMORY_HBM")
        except BaseException as e:
            utils.print_error_log(
                "rtMalloc on HBM failed, mem_len: %s bytes, error msg: %s, HBM memory info: %s"
                % (
                    real_mem_len,
                    e,
                    self.get_memory_info_ex("RT_MEMORYINFO_HBM"),
                )
            )
            raise
        try:
            self.memcpy(
                c_memory_p, real_mem_len, data, len(data), "RT_MEMCPY_HOST_TO_DEVICE"
            )
        except BaseException:
            self._safe_free("rtFree", c_memory_p, "copy_bin_to_hbm")
            raise
        return c_memory_p

    def get_data_from_hbm(self, c_memory_p: ctypes.c_void_p, data_size: int):
        """
        Get data from hbm

        Parameters
        ----------
        c_memory_p: ctypes.c_void_p
            a void* which points to the hbm address you want to access
        data_size: int
            data size in bytes

        Returns
        -------
        data: bytes or ctypes.Array
            Above 8192 bytes this is a view valid only until host_free.
        pointer: ctypes.c_void_p
            Host allocation owned by the caller. Release it with host_free.
        """
        if not isinstance(c_memory_p, ctypes.c_void_p):
            c_memory_p = ctypes.c_void_p(c_memory_p)
        c_buffer_p = self.host_malloc(data_size)
        try:
            self.memcpy(
                c_buffer_p, data_size, c_memory_p, data_size, "RT_MEMCPY_DEVICE_TO_HOST"
            )
            if data_size > 8192:
                c_buffer = (ctypes.c_char * data_size).from_address(c_buffer_p.value)
            else:
                c_buffer = ctypes.string_at(c_buffer_p, data_size)
        except BaseException:
            self._safe_free("rtFreeHost", c_buffer_p, "get_data_from_hbm")
            raise
        return c_buffer, c_buffer_p

    @staticmethod
    def _to_memcpy_src_ptr(data: Union[bytes, ctypes.c_void_p]):
        if isinstance(data, bytes):
            return ctypes.c_char_p(data)
        if isinstance(data, ctypes.c_void_p):
            return data
        raise TypeError("Runtime function memcpy supports bytes or c_void_p only!")

    # 'pylint: disable=unused-argument
    def memcpy(
        self,
        c_memory_p: ctypes.c_void_p,
        memory_size: int,
        data: Union[bytes, ctypes.c_void_p],
        data_size: int,
        memcpy_kind: str = "RT_MEMCPY_HOST_TO_HOST",
        retry_count: int = 0,
    ) -> None:
        """
        Do memory copy on Ascend

        Parameters
        ----------
        c_memory_p: ctypes.c_void_p
            copy data to this buffer pointer
        memory_size: int
            copy size
        data: Union[bytes, ctypes.c_void_p]
            which data need to copy, can be bytes data or a buffer pointer
        data_size: int
            data size
        memcpy_kind: str, optional
            memcpy_kind default is "RT_MEMCPY_HOST_TO_HOST", see rts_info.rt_memcpy_kind
        retry_count: int, optional
            retry count, don't set it, if failed will retry 3 times
        """
        self._validate_uint64_size(memory_size, "memcpy memory_size")
        self._validate_uint64_size(data_size, "memcpy data_size")
        c_data_p = self._to_memcpy_src_ptr(data)
        self.rtsdll.rtMemcpy.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtMemcpy(
            c_memory_p,
            ctypes.c_uint64(memory_size),
            c_data_p,
            ctypes.c_uint64(data_size),
            rts_info.RT_MEMCPY_KIND[memcpy_kind],
        )
        try:
            self._check_rt_error(rt_error, "rtMemcpy")
        except RuntimeError as err:
            if retry_count >= 3:
                raise RuntimeError("After three retries, memcpy still fails") from err
            time.sleep(1)
            self.memcpy(
                c_memory_p, memory_size, data, data_size, memcpy_kind, retry_count + 1
            )

    @staticmethod
    def _validate_uint32(value: int, field_name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(
                "Invalid %s value type, expected int: %s" % (field_name, type(value))
            )
        if not 0 <= value <= UINT32_MAX:
            raise RuntimeError(
                "Invalid %s value, out of uint32_t range: %d" % (field_name, value)
            )

    @staticmethod
    def _validate_uint64_size(value: int, field_name: str) -> None:
        if type(value) is not int:
            raise TypeError(f"Invalid {field_name}, expected int")
        if not 0 <= value <= UINT64_MAX:
            raise ValueError(
                f"Invalid {field_name} value {value}, "
                f"out of uint64_t range [0, {UINT64_MAX}]"
            )

    def memset(
        self, c_memory_p: ctypes.c_void_p, memory_size: int, data: int, count: int
    ):
        """
        Fill memory with rtMemset

        Parameters
        ----------
        c_memory_p: ctypes.c_void_p
            a void* to the memory
        memory_size: int
            destination capacity in bytes
        data: int
            uint32_t value used to fill the memory
        count: int
            number of bytes to fill

        Returns
        -------
        None
        """
        self._validate_uint32(data, "memset")
        self._validate_uint64_size(memory_size, "memset memory_size")
        self._validate_uint64_size(count, "memset count")
        if count > memory_size:
            raise ValueError(
                f"memset count {count} exceeds memory_size {memory_size} in bytes; "
                "expected 0 <= count <= memory_size"
            )
        c_data_size = ctypes.c_uint64(count)
        c_data = ctypes.c_uint32(data)
        c_memory_size = ctypes.c_uint64(memory_size)
        self.rtsdll.rtMemset.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtMemset(c_memory_p, c_memory_size, c_data, c_data_size)
        self.parse_error(rt_error, "rtMemset")

    def api_call(self, rt_api_name: str, extra_log: Optional[str], *api_args):
        api = getattr(self.rtsdll, rt_api_name)
        start_time = time.time()
        api.restype = ctypes.c_uint64
        rt_error = api(*api_args)
        self.parse_error(
            rt_error, rt_api_name, f"costs {round(time.time() - start_time, 3)} seconds"
        )

    def get_c2c_ctrl_addr(self):
        """
        rtError_t rtGetC2cCtrlAddr(uint64_t *addr, uint32_t *len)
        """
        ret_addr = (ctypes.c_uint64 * 8)()
        ret_len = (ctypes.c_uint32 * 8)()
        self.api_call("rtGetC2cCtrlAddr", None, ret_addr, ret_len)
        return ctypes.c_void_p(ret_addr[0])

    def malloc(
        self,
        memory_size: int,
        memory_type: str = "RT_MEMORY_DEFAULT",
        memory_policy: str = "RT_MEMORY_POLICY_NONE",
    ) -> ctypes.c_void_p:
        """
        Malloc a buffer on device

        Parameters
        ----------
        memory_size: int
            memory size
        memory_type: str, optional
            memory type
        memory_policy: str, optional
            memory police

        Returns
        -------
        hbm buffer pointer
        """
        self._validate_uint64_size(memory_size, "malloc memory_size")
        c_memory_p = ctypes.c_void_p()
        c_memory_size = ctypes.c_uint64(memory_size)
        self.rtsdll.rtMalloc.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtMalloc(
            ctypes.c_void_p(ctypes.addressof(c_memory_p)),
            c_memory_size,
            rts_info.RT_MEMORY_TYPE[memory_type]
            | rts_info.RT_MEMORY_POLICY[memory_policy],
        )
        self._check_rt_error(
            rt_error, "rtMalloc", ", trying to allocate %d bytes" % memory_size
        )
        try:
            self.memcpy(
                c_memory_p,
                memory_size,
                secrets.token_bytes(memory_size),
                memory_size,
                "RT_MEMCPY_HOST_TO_DEVICE",
            )
        except BaseException:
            self._safe_free("rtFree", c_memory_p, "malloc")
            raise
        return c_memory_p

    def host_malloc(self, memory_size: int) -> ctypes.c_void_p:
        """
        Malloc a buffer on host

        Parameters
        ----------
        memory_size: int
            memory size


        Returns
        -------
        hbm buffer pointer
        """
        self._validate_uint64_size(memory_size, "host_malloc memory_size")
        c_memory_p = ctypes.c_void_p()
        c_memory_size = ctypes.c_uint64(memory_size)
        self.rtsdll.rtMallocHost.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtMallocHost(
            ctypes.c_void_p(ctypes.addressof(c_memory_p)), c_memory_size
        )
        self._check_rt_error(
            rt_error, "rtMallocHost", ", trying to allocate %d bytes" % memory_size
        )
        return c_memory_p

    def free(self, c_memory_p: ctypes.c_void_p):
        """
        free
        """
        rt_error = self._free_memory("rtFree", c_memory_p)
        self.parse_error(rt_error, "rtFree")

    def host_free(self, c_memory_p: ctypes.c_void_p):
        """
        host free
        """
        rt_error = self._free_memory("rtFreeHost", c_memory_p)
        self.parse_error(rt_error, "rtFreeHost")

    def launch_kernel(
        self,
        stub_func: ctypes.c_void_p,
        block_dim: int,
        args: tuple,
        s_args: int,
        sm_desc: ctypes.c_uint64,
        stream: ctypes.c_uint64,
    ) -> int:
        """
        launch kernel
        """
        c_block_dim = ctypes.c_uint32(block_dim)
        c_args = ctypes.c_uint64 * s_args
        c_args_p = c_args(*args)
        c_s_args = ctypes.c_uint32(s_args * 8)
        c_sm_dec = ctypes.c_void_p(sm_desc)
        self.rtsdll.rtKernelLaunch.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtKernelLaunch(
            stub_func,
            c_block_dim,
            ctypes.c_void_p(ctypes.addressof(c_args_p)),
            c_s_args,
            c_sm_dec,
            stream,
        )
        self.parse_error(rt_error, "rtKernelLaunch")
        if isinstance(rt_error, ctypes.c_uint64):
            rt_error = rt_error.value
        return rt_error

    def synchronize_with_stream(self, stream: ctypes.c_uint64) -> int:
        """
        synchronize with stream
        """
        self.rtsdll.rtStreamSynchronize.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtStreamSynchronize(stream)
        self.parse_error(rt_error, "rtStreamSynchronize")
        if isinstance(rt_error, ctypes.c_uint64):
            rt_error = rt_error.value
        return rt_error

    def reset(self, device_id=None):
        """
        reset
        """
        if device_id is None:
            device_id = self.device_id
        try:
            self.rtsdll.rtDeviceReset.restype = ctypes.c_uint64
            rt_error = self.rtsdll.rtDeviceReset(ctypes.c_int32(device_id))
            self.parse_error(rt_error, "rtDeviceReset")
        finally:
            self._clear_env()

    def start_online_profiling(self, stream: ctypes.c_uint64, profiling_count: int):
        """
        start online profiling
        """
        self.rtsdll.rtStartOnlineProf.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtStartOnlineProf(
            stream, ctypes.c_uint32(profiling_count)
        )
        self.parse_error(rt_error, "rtStartOnlineProf")

    def stop_online_profiling(self, stream: ctypes.c_uint64):
        """
        stop online profiling
        """
        self.rtsdll.rtStopOnlineProf.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtStopOnlineProf(stream)
        self.parse_error(rt_error, "rtStopOnlineProf")

    def get_online_profiling_data(self, stream: ctypes.c_uint64, profiling_count: int):
        """
        get online profiling data
        """
        c_structs = (rtProfDataInfo_t * profiling_count)()
        c_structs_p = ctypes.cast(c_structs, ctypes.POINTER(rtProfDataInfo_t))
        c_profdata_id = ctypes.c_uint32(profiling_count)
        self.rtsdll.rtGetOnlineProfData.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtGetOnlineProfData(stream, c_structs_p, c_profdata_id)
        self.parse_error(rt_error, "rtGetOnlineProfData")
        return c_structs_p

    def _parse_error_code(self, error_type: int, error_code: int) -> str:
        if self.camodel:
            if error_code == 3:
                return "CAMODEL_NULL_CONTEXT"
            else:
                return INVALID_VALUE
        if error_code >= len(rts_info.RT_ERROR_CODE_DICT[error_type]):
            return INVALID_VALUE
        return rts_info.RT_ERROR_CODE_DICT[error_type][error_code]

    @staticmethod
    def _normalize_rt_error(rt_error) -> int:
        if isinstance(rt_error, ctypes.c_uint64):
            return rt_error.value
        if isinstance(rt_error, int) and not isinstance(rt_error, bool):
            return rt_error
        raise TypeError("Invalid rt_error type %s" % str(type(rt_error)))

    def _check_rt_error(self, rt_error, rt_api_name: str, extra_info: str = "") -> None:
        self.parse_error(rt_error, rt_api_name, extra_info)
        self._raise_for_rt_error(rt_error, rt_api_name, extra_info)

    def _raise_for_rt_error(
        self, rt_error, rt_api_name: str, extra_info: str = ""
    ) -> None:
        error_code = self._normalize_rt_error(rt_error)
        if error_code:
            raise RuntimeError(
                f"Runtime API call {rt_api_name}() failed with error code: {error_code:#x}{extra_info}"
            )

    def parse_error(
        self, rt_error: ctypes.c_uint64, rt_api_name: str, extra_info: str = ""
    ) -> None:
        """
        parse error
        """
        rt_error = self._normalize_rt_error(rt_error)
        if rt_error == 0x00:
            logger.log_info("Runtime API call %s() success." % rt_api_name)
            return

        rt_error_magic = rt_error & 0xFF000000
        if rt_error_magic != 0x07000000 and not self.camodel:
            extra_info = f" from {rt_api_name}(){extra_info}"
            utils.print_error_log(
                "Received invalid runtime error code: " + hex(rt_error) + extra_info
            )
            return
        self._log_runtime_error(rt_error, rt_api_name, extra_info)

    def _log_runtime_error(self, rt_error: int, rt_api_name: str, extra_info: str):
        rt_error_type = rt_error & 0x00FF0000
        if rt_error_type not in rts_info.RT_ERROR_CODE_DICT and not self.camodel:
            utils.print_error_log(
                f"Invalid runtime error type from {rt_api_name}(): {rt_error:#x}{extra_info}"
            )
            return
        rt_error_code = rt_error & 0x0000FFFF
        utils.print_error_log(
            "Runtime API call "
            + rt_api_name
            + "() failed: "
            + self._parse_error_code(rt_error_type, rt_error_code)
            + f" ({rt_error:#x}){extra_info}"
        )
        return

    def get_memory_info_ex(self, memory_info_type: str):
        """
        get memory info ex
        """
        if memory_info_type not in rts_info.MEMORY_INFO_TYPE:
            raise RuntimeError("Invalid memory info type: %s" % memory_info_type)
        _free = (ctypes.c_size_t * 1)()
        _total = (ctypes.c_size_t * 1)()
        self.rtsdll.rtMemGetInfoEx.restype = ctypes.c_uint64
        rt_error = self.rtsdll.rtMemGetInfoEx(
            rts_info.MEMORY_INFO_TYPE[memory_info_type], _free, _total
        )
        self.parse_error(rt_error, "rtMemGetInfoEx")
        return _free[0], _total[0]

    def _make_kernel_launch_callback(self):
        def update_op_system_run_cfg(
            cfg_addr_ptr: ctypes.c_void_p, cfg_len: ctypes.c_uint32
        ):
            utils.print_info_log("start to execute UpdateOpSystemRunCfg")
            if cfg_addr_ptr is None or cfg_len < ctypes.sizeof(ctypes.c_size_t):
                utils.print_error_log(
                    f"UpdateOpSystemRunCfg failed, invalid config address {cfg_addr_ptr} "
                    f"or invalid length {cfg_len}, "
                    f"expected length >= {ctypes.sizeof(ctypes.c_size_t)}"
                )
                return rts_info.ACL_ERROR_RT_PARAM_INVALID
            return self._fill_kernel_config(cfg_addr_ptr)

        callback_type = ctypes.CFUNCTYPE(
            ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32
        )
        return callback_type(update_op_system_run_cfg)

    def _fill_kernel_config(self, cfg_addr_ptr):
        dev_id = ctypes.c_int32(0)
        offset = ctypes.c_uint64(0)
        self.rtsdll.rtGetDevice.restype = ctypes.c_int32
        rt_err = self.rtsdll.rtGetDevice(ctypes.byref(dev_id))
        if rt_err != rts_info.RT_ERROR_NONE:
            utils.print_error_log(f"rtGetDevice failed with error code {rt_err}")
        else:
            self.rtsdll.rtGetL2CacheOffset.restype = ctypes.c_int32
            rt_err = self.rtsdll.rtGetL2CacheOffset(dev_id, ctypes.byref(offset))
            if rt_err != rts_info.RT_ERROR_NONE:
                if rt_err == rts_info.ACL_ERROR_RT_FEATURE_NOT_SUPPORT:
                    utils.print_warn_log(
                        f"Can not get L2 cache offset, feature not supported, device id = {dev_id.value}"
                    )
                else:
                    utils.print_error_log(
                        f"rtGetL2CacheOffset failed for device {dev_id.value} "
                        f"with error code {rt_err}"
                    )
            else:
                addr_ptr = ctypes.cast(cfg_addr_ptr, ctypes.POINTER(ctypes.c_uint64))
                addr_ptr[0] = offset
                utils.print_info_log(
                    f"Execute UpdateOpSystemRunCfg successfully, l2 cache offset is {offset.value}, "
                    f"device id = {dev_id.value}"
                )
        return rt_err

    def register_kernel_launch_fill_func(self):
        self.update_op_system_run_cfg_callback = self._make_kernel_launch_callback()
        if os.getenv("AUTO_USE_UC_MEMORY") in (None, "", "1"):
            self.rtsdll.rtRegKernelLaunchFillFunc.restype = ctypes.c_uint64
            g_op_system_run_cfg = "g_opSystemRunCfg".encode("UTF-8")
            g_op_system_run_cfg_p = ctypes.c_char_p(g_op_system_run_cfg)
            rt_error = self.rtsdll.rtRegKernelLaunchFillFunc(
                g_op_system_run_cfg_p, self.update_op_system_run_cfg_callback
            )
            if rt_error != rts_info.RT_ERROR_NONE:
                if rt_error == rts_info.ACL_ERROR_RT_FEATURE_NOT_SUPPORT:
                    utils.print_warn_log(
                        "Can not register kernel launch fill function, feature not supported"
                    )
                else:
                    utils.print_error_log(
                        f"rtRegKernelLaunchFillFunc register failed, ret = {rt_error}"
                    )
            else:
                utils.print_debug_log("rtRegKernelLaunchFillFunc register succeeded")
