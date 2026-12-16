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

from ms_interface.single_op_test_frame.common.ascend_tbe_op import (
    AscendOpKernel,
    AscendOpKernelRunner,
)
from ms_interface.single_op_test_frame.runtime.rts_api import AscendRTSApi
from conftest import MSAICERR_PATH
import os
import pytest
import sys
import ctypes
from unittest.mock import Mock

te = Mock(name="te")
te.__name__ = "te"
sys.modules["te"] = te

sys.path.append(MSAICERR_PATH)


@pytest.fixture(name="rts_api")
def _rts_api(mocker):
    mocker.patch.object(AscendRTSApi, "_load_runtime_so", return_value=None)
    rtsapi = AscendRTSApi()
    rtsapi.rtsdll = Mock()
    return rtsapi


@pytest.fixture(name="mdata")
def _mdata():
    return {"1": 1}


class TestClassAscendOpKernelRunner:
    @staticmethod
    def test_get_c2c_ctrl_addr_without_api_call(mocker):
        mocker.patch.object(AscendRTSApi, "__init__", return_value=None)
        rtsapi = AscendRTSApi()
        mocker.patch.object(AscendRTSApi, "api_call", return_value=None)
        res = rtsapi.get_c2c_ctrl_addr()
        assert res.value is None

    def test_register_kernel_launch_fill_func(self, mocker):
        mocker.patch.object(AscendRTSApi, "__init__", return_value=None)
        rtsapi = AscendRTSApi()
        mock_rtsdll = Mock()
        rtsapi.rtsdll = mock_rtsdll

        mock_rtsdll.rtRegKernelLaunchFillFunc.return_value = 0
        rtsapi.register_kernel_launch_fill_func()

        mock_rtsdll.rtRegKernelLaunchFillFunc.return_value = 207000
        rtsapi.register_kernel_launch_fill_func()

        mock_rtsdll.rtRegKernelLaunchFillFunc.return_value = -1
        rtsapi.register_kernel_launch_fill_func()

        rtsapi.update_op_system_run_cfg_callback(None, 10)

        mock_rtsdll.rtGetDevice.return_value = 1
        assert rtsapi.update_op_system_run_cfg_callback(1, 10) == 1

        mock_rtsdll.rtGetDevice.return_value = 0
        mock_rtsdll.rtGetL2CacheOffset.return_value = 207000
        assert rtsapi.update_op_system_run_cfg_callback(1, 10) == 207000

        mock_rtsdll.rtGetDevice.return_value = 0
        mock_rtsdll.rtGetL2CacheOffset.return_value = 1
        assert rtsapi.update_op_system_run_cfg_callback(1, 10) == 1

        mock_rtsdll.rtGetDevice.return_value = 0
        mock_rtsdll.rtGetL2CacheOffset.return_value = 0
        mocker.patch.object(ctypes, "cast", return_value=[0])
        assert rtsapi.update_op_system_run_cfg_callback(1, 10) == 0

    @pytest.mark.parametrize(
        "rt_error", [ctypes.c_uint64(0), ctypes.c_uint64(1), 0x07000000]
    )
    @staticmethod
    def test_parse_error(rts_api, rt_error):
        res = rts_api.parse_error(rt_error, "rtStreamDestroy")
        assert res is None

    def test_parse_error_invalid(self, rts_api):
        with pytest.raises(TypeError):
            rts_api.parse_error("xxx", "rtStreamDestroy")

    def test_load_runtime_so(self, mocker):
        mock_environ = {"LD_LIBRARY_PATH": "/mock/lib/path"}
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.dict(os.environ, mock_environ, clear=False)
        mocker.patch("ctypes.CDLL", return_value=Mock())
        rtsapi = AscendRTSApi()
        assert getattr(rtsapi, "_load_runtime_so")() is None

    def test_memcpy(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtMemcpy", return_value=0)
        assert rts_api.memcpy(ctypes.c_void_p(0), 1, b"0x00", 1) is None

        assert rts_api.memcpy(ctypes.c_void_p(0), 10, ctypes.c_void_p(0), 10) is None

    def test_init_simulator_so_path(self, mocker, rts_api):
        with pytest.raises(RuntimeError):
            getattr(rts_api, "_init_simulator_so_path")(
                "pv", "soc_version", "/lib/path"
            )

        mocker.patch("os.path.exists", return_value=True)
        so_full_path_list, addition_ld_lib_path = getattr(
            rts_api, "_init_simulator_so_path"
        )("pv", "soc_version", "/lib/path")
        assert len(so_full_path_list) == 4
        root = os.path.realpath("/lib/path")
        assert addition_ld_lib_path == f"{root}/soc_version/lib:{root}/common/data"

        with pytest.raises(RuntimeError):
            mocker.patch("os.path.exists", side_effect=[True, False, False])
            getattr(rts_api, "_init_simulator_so_path")(
                "pv", "soc_version", "/lib/path"
            )

    def test_dll_simulator_so(self, mocker, rts_api):
        mock_environ = {"LD_LIBRARY_PATH": "/mock/lib/path"}
        mocker.patch.dict(os.environ, mock_environ, clear=False)
        setattr(rts_api, "_simulator_dlls", [])

        with pytest.raises(RuntimeError):
            mocker.patch("ctypes.CDLL", side_effect=[OSError(), Mock()])
            getattr(rts_api, "_dll_simulator_so")(
                ["so_path1", "so_path1"], "ld_lib_paths", "simulator_dump_path"
            )

        with pytest.raises(RuntimeError):
            mocker.patch("ctypes.CDLL", side_effect=[Mock(), OSError()])
            getattr(rts_api, "_dll_simulator_so")(
                ["so_path1", "so_path1"], "ld_lib_paths", "simulator_dump_path"
            )

        mocker.patch("ctypes.CDLL", return_value=Mock())
        assert (
            getattr(rts_api, "_dll_simulator_so")(
                ["so_path1", "so_path1"], "ld_lib_paths", "simulator_dump_path"
            )
            is None
        )

    def test_load_simulator_so(self, mocker, rts_api):
        with pytest.raises(TypeError):
            getattr(rts_api, "_load_simulator_so")()

        with pytest.raises(ValueError):
            getattr(rts_api, "_load_simulator_so")("simulator_mode")

        with pytest.raises(RuntimeError):
            getattr(rts_api, "_load_simulator_so")("pv")

        mocker.patch("os.path.exists", return_value=True)
        mocker.patch.object(
            rts_api, "_init_simulator_so_path", return_value=(Mock(), Mock())
        )
        mocker.patch.object(rts_api, "_dll_simulator_so", return_value=None)
        getattr(rts_api, "_load_simulator_so")("pv", simulator_lib_path="/lib/path")

    def test_get_device_info(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtGetDeviceInfo", return_value=0)
        res = rts_api.get_device_info(0, "MODULE_TYPE_SYSTEM", "INFO_TYPE_ENV")
        assert res == "FPGA"

    def test_create_context(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtCtxCreate", return_value=0)
        rts_api.device_id = 0
        res = rts_api.create_context("RT_CTX_NORMAL_MODE")
        assert isinstance(res, ctypes.c_void_p)

    def test_destroy_context(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtCtxDestroy", return_value=0)
        ptr = ctypes.c_void_p(0)

        with pytest.raises(ValueError):
            rts_api.destroy_context()

        with pytest.raises(ValueError):
            rts_api.destroy_context(ptr)

        rts_api.context_storage = [ptr]
        assert rts_api.destroy_context(ptr) is None

    def test_set_context(self, mocker, rts_api):
        ptr = ctypes.c_void_p(0)
        with pytest.raises(ValueError):
            rts_api.set_context(ptr)

        mocker.patch.object(rts_api.rtsdll, "rtCtxSetCurrent", return_value=0)
        rts_api.context_storage = [ptr]
        assert rts_api.set_context(ptr) is None

    def test_context_alias_lifecycle(self, rts_api):
        first, second = ctypes.c_void_p(1), ctypes.c_void_p(2)
        rts_api.context_storage = [first, second]
        rts_api.context = second
        dll = rts_api.rtsdll
        dll.rtCtxSetCurrent.side_effect = [0x07070002, 0]
        dll.rtCtxDestroy.return_value = 0
        with pytest.raises(RuntimeError, match="rtCtxSetCurrent"):
            rts_api.set_context(ctypes.c_void_p(1))
        assert rts_api.context is second
        rts_api.set_context(ctypes.c_void_p(1))
        assert rts_api.context is first
        rts_api.destroy_context(ctypes.c_void_p(2))
        assert rts_api.context is first
        rts_api.destroy_context()
        assert rts_api.context is None
        with pytest.raises(ValueError):
            rts_api.destroy_context(ctypes.c_void_p(1))
        assert dll.rtCtxDestroy.call_count == 2

    def test_create_stream(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtStreamCreate", return_value=0)
        res = rts_api.create_stream()
        assert isinstance(res, ctypes.c_void_p)

    def test_destroy_stream(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtStreamDestroy", return_value=0)
        assert rts_api.destroy_stream(ctypes.c_void_p(0)) is None

    def test_register_device_binary_kernel(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtDevBinaryRegister", return_value=0)
        mocker.patch(
            "ms_interface.single_op_test_frame.utils.file_util.read_file",
            return_value=b"0x00",
        )
        res = rts_api.register_device_binary_kernel("kernel_path", "")
        assert isinstance(res, ctypes.c_void_p)

    @pytest.mark.parametrize("status", [0, 0x07080008])
    def test_runner_unregisters_binary_on_exit(self, mocker, rts_api, tmp_path, status):
        kernel_file = tmp_path / "op.o"
        kernel_file.write_bytes(b"kernel")
        metadata = tmp_path / "op.json"
        metadata.write_text('{"kernelName": "op"}', encoding="utf-8")
        kernel = AscendOpKernel(str(kernel_file), str(metadata))
        param = Mock()
        dll = rts_api.rtsdll

        def register(_binary, out):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = 0x4000
            return 0

        dll.rtDevBinaryRegister.side_effect = register
        dll.rtDevBinaryUnRegister.return_value = status
        dll.rtFunctionRegister.return_value = 0
        dll.rtKernelLaunch.return_value = dll.rtStreamSynchronize.return_value = 0
        dll.rtRegKernelLaunchFillFunc.return_value = dll.rtSetDevice.return_value = 0
        dll.rtStreamCreate.return_value = dll.rtStreamDestroy.return_value = 0
        dll.rtDeviceReset.return_value = 0
        mocker.patch.object(AscendOpKernelRunner, "get_rts_api", return_value=rts_api)
        warn = mocker.patch("ms_interface.utils.print_warn_log")
        error = mocker.patch("ms_interface.utils.print_error_log")
        with AscendOpKernelRunner() as runner:
            runner.cache_kernel_param(param)
            assert runner._execute_kernel(kernel, [1], 1, 0) == [0, 0]
            assert kernel.is_registered_to_device()
            assert 0x4000 in rts_api.kernel_binary_storage
        assert not kernel.is_registered_to_device()
        param.release_device.assert_called_once()
        dll.rtDevBinaryUnRegister.assert_called_once()
        assert dll.rtDevBinaryUnRegister.call_args[0][0].value == 0x4000
        dll.rtStreamDestroy.assert_called_once()
        dll.rtDeviceReset.assert_called_once()
        error.assert_not_called()
        if status:
            warn.assert_called_once()
            assert "rtDevBinaryUnRegister" in warn.call_args[0][0]
            assert hex(status) in warn.call_args[0][0]
            assert 0x4000 in rts_api.kernel_binary_storage
        else:
            warn.assert_not_called()
            assert not rts_api.kernel_binary_storage
            assert not rts_api.kernel_name_storage

    def test_unregister_device_binary_kernel(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtDevBinaryUnRegister", return_value=0)
        ptr = ctypes.c_void_p(0x4000)
        rts_api.kernel_binary_storage = {ptr.value: b"kernel"}
        rts_api.kernel_name_storage = {ptr.value: Mock()}
        res = rts_api.unregister_device_binary_kernel(ptr)
        assert res is None
        with pytest.raises(ValueError, match="kernel binary storage"):
            rts_api.register_function(ptr, "kernel_name", 0)
        rts_api.rtsdll.rtFunctionRegister.assert_not_called()

    def test_register_function(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtFunctionRegister", return_value=0)

        ptr = ctypes.c_void_p(0x4000)
        rts_api.kernel_binary_storage[ptr.value] = b"kernel"
        first = rts_api.register_function(ptr, "kernel_name", 0)
        second = rts_api.register_function(ptr, "kernel_name", 0)
        assert rts_api.kernel_name_storage[ptr.value] == [first, second]

    def test_copy_bin_file_to_hbm(self, mocker, rts_api):
        with pytest.raises(TypeError):
            mocker.patch(
                "ms_interface.single_op_test_frame.utils.file_util.read_file",
                return_value="0x00",
            )
            rts_api.copy_bin_file_to_hbm("/bin/path")

        ptr = ctypes.c_void_p(0)
        mocker.patch(
            "ms_interface.single_op_test_frame.utils.file_util.read_file",
            return_value=b"0x00",
        )
        mocker.patch.object(rts_api, "malloc", return_value=ptr)
        mocker.patch.object(rts_api, "memcpy", return_value=None)
        mocker.patch.object(rts_api, "get_memory_info_ex", return_value=0)
        res = rts_api.copy_bin_file_to_hbm("/bin/path")
        assert res == ptr

        with pytest.raises(Exception):
            mocker.patch.object(rts_api, "malloc", side_effect=[OSError])
            res = rts_api.copy_bin_file_to_hbm("/bin/path")

    @pytest.fixture
    def host_buffer(self, rts_api, size):
        buffer = ctypes.create_string_buffer(b"x" * size)

        def allocate(out, length):
            assert length.value == size
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(
                buffer
            )
            return 0

        dll = rts_api.rtsdll
        dll.rtMallocHost.side_effect = allocate
        dll.rtMemcpy.return_value = 0
        dll.rtFreeHost.return_value = 0
        return buffer

    @pytest.mark.parametrize("size", [10, 8192, 8193])
    def test_get_data_from_hbm(self, rts_api, size, host_buffer):
        dll = rts_api.rtsdll
        data, ptr = rts_api.get_data_from_hbm(0x1000, size)
        assert bytes(data) == b"x" * size
        assert ptr.value == ctypes.addressof(host_buffer)
        assert dll.rtMemcpy.call_args[0][2].value == 0x1000
        dll.rtFreeHost.assert_not_called()
        rts_api.host_free(ptr)
        dll.rtFreeHost.assert_called_once_with(ptr)

    @pytest.mark.parametrize("size", [128, 8193])
    def test_check_magic_releases_host(self, mocker, rts_api, size, host_buffer):
        mocker.patch.object(AscendOpKernel, "MagicMemorySize", size)
        host_buffer.value = bytes([AscendOpKernel.MagicData]) * size
        runner = AscendOpKernelRunner.__new__(AscendOpKernelRunner)
        runner.ascend_device = rts_api
        assert runner._check_magic(0x1000, "head") is False
        free = rts_api.rtsdll.rtFreeHost
        free.assert_called_once()
        assert free.call_args[0][0].value == ctypes.addressof(host_buffer)

    @pytest.mark.parametrize(
        "operation,args,successes,release",
        [
            ("malloc", (32,), 0, "rtFree"),
            ("copy_bin_to_hbm", (b"payload",), 1, "rtFree"),
            ("get_data_from_hbm", (0x1000, 32), 0, "rtFreeHost"),
        ],
    )
    @pytest.mark.parametrize(
        "result, detail",
        [(0, None), (7, "rt_error=0x7"), (OSError("cleanup failed"), "cleanup failed")],
    )
    def test_copy_exhausts_retries_and_releases_allocation(
        self, mocker, rts_api, operation, args, successes, release, result, detail
    ):
        sleep = mocker.patch("time.sleep")
        log = mocker.patch("ms_interface.utils.print_warn_log")
        error = mocker.patch("ms_interface.utils.print_error_log")
        dll = rts_api.rtsdll

        def allocate(out, *_args):
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = 0x4000
            return 0

        dll.rtMalloc.side_effect = dll.rtMallocHost.side_effect = allocate
        dll.rtMemcpy.side_effect = [0] * successes + [ctypes.c_uint64(1)] * 4
        free = getattr(dll, release)
        free.side_effect = [result]
        with pytest.raises(RuntimeError, match="After three retries") as exc:
            getattr(rts_api, operation)(*args)
        assert "rtMemcpy" in str(exc.value.__cause__)
        assert sleep.call_count == 3
        assert dll.rtMemcpy.call_count == successes + 4
        free.assert_called_once()
        assert free.call_args[0][0].value == 0x4000
        assert error.call_count == 4
        assert all("rtMemcpy" in call[0][0] for call in error.call_args_list)
        if detail is None:
            log.assert_not_called()
            return
        log.assert_called_once()
        assert f"{operation} ({release})" in log.call_args[0][0]
        assert detail in log.call_args[0][0]

    @pytest.mark.parametrize(
        "capacity, value, count, error",
        [
            (4, -1, 4, RuntimeError),
            (4, 2**32, 4, RuntimeError),
            (4, True, 4, TypeError),
            (-1, 0, 4, ValueError),
            (4, 0, False, TypeError),
            (4, 0, 5, ValueError),
        ],
    )
    def test_memset_rejects_invalid_args_before_dispatch(
        self, rts_api, capacity, value, count, error
    ):
        with pytest.raises(error, match="memset") as exc:
            rts_api.memset(ctypes.c_void_p(1), capacity, value, count)
        if capacity < 0:
            assert str(exc.value) == (
                "Invalid memset memory_size value -1, "
                "out of uint64_t range [0, 18446744073709551615]"
            )
        elif count > capacity:
            assert str(exc.value) == (
                "memset count 5 exceeds memory_size 4 in bytes; "
                "expected 0 <= count <= memory_size"
            )
        rts_api.rtsdll.rtMemset.assert_not_called()

    def test_memset(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtMemset", return_value=0)
        assert rts_api.memset(ctypes.c_void_p(0), 1, 1, 1) is None

    def test_api_call(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtMemset", return_value=0)
        assert rts_api.api_call("rtMemset", ctypes.c_void_p(0), 1, 1, 1) is None

    def test_get_c2c_ctrl_addr(self, mocker, rts_api):
        mocker.patch.object(rts_api, "api_call", return_value=None)
        res = rts_api.get_c2c_ctrl_addr()
        assert isinstance(res, ctypes.c_void_p)

    def test_malloc(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtMalloc", return_value=0)
        mocker.patch.object(rts_api, "memcpy", return_value=None)
        assert isinstance(rts_api.malloc(1), ctypes.c_void_p)

    def test_free(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtFree", return_value=0)
        assert rts_api.free(ctypes.c_void_p) is None

    def test_host_free(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtFreeHost", return_value=0)
        assert rts_api.host_free(ctypes.c_void_p) is None

    def test_launch_kernel(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtKernelLaunch", return_value=0)
        assert (
            rts_api.launch_kernel(ctypes.c_void_p(0), 1, (), 1, 0, ctypes.c_uint64(0))
            == 0
        )

        mocker.patch.object(
            rts_api.rtsdll, "rtKernelLaunch", return_value=ctypes.c_uint64(0)
        )
        assert (
            rts_api.launch_kernel(ctypes.c_void_p(0), 1, (), 1, 0, ctypes.c_uint64(0))
            == 0
        )

    def test_synchronize_with_stream(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtStreamSynchronize", return_value=0)
        assert rts_api.synchronize_with_stream(ctypes.c_uint64(0)) == 0

        mocker.patch.object(
            rts_api.rtsdll, "rtStreamSynchronize", return_value=ctypes.c_uint64(0)
        )
        assert rts_api.synchronize_with_stream(ctypes.c_uint64(0)) == 0

    def test_reset(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtDeviceReset", return_value=0)
        mocker.patch.object(rts_api, "_clear_env", return_value=None)
        rts_api.device_id = 0
        assert rts_api.reset() is None
        assert rts_api.reset(0) is None

    def test_start_online_profing(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtStartOnlineProf", return_value=0)
        assert rts_api.start_online_profiling(ctypes.c_uint64(0), 0) is None

    def test_stop_online_profiling(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtStopOnlineProf", return_value=0)
        assert rts_api.stop_online_profiling(ctypes.c_uint64(0)) is None

    def test_get_online_profiling_data(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtGetOnlineProfData", return_value=0)
        res = rts_api.get_online_profiling_data(ctypes.c_uint64(0), 0)
        assert res is not None

    def test_get_memory_info_ex(self, mocker, rts_api):
        mocker.patch.object(rts_api.rtsdll, "rtMemGetInfoEx", return_value=0)
        with pytest.raises(RuntimeError):
            rts_api.get_memory_info_ex("memory_info")
        res = rts_api.get_memory_info_ex("RT_MEMORYINFO_DDR")
        assert len(res) == 2

    def test_clear_env(self, mocker, rts_api):
        mock_environ = {"LD_LIBRARY_PATH": "/mock/lib/path"}
        mocker.patch.dict(os.environ, mock_environ, clear=False)
        setattr(rts_api, "_simulator_mode", "mode1")
        assert getattr(rts_api, "_clear_env")() is None
