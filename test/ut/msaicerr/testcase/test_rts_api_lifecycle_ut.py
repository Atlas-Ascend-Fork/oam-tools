#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ----------------------------------------------------------------------------
# Copyright (c) 2026 Huawei Technologies Co., Ltd.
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

import ctypes
import os
from unittest.mock import Mock

import pytest

from ms_interface.single_op_test_frame.runtime import rts_api as rts_api_mod
from ms_interface.single_op_test_frame.runtime.rts_api import (
    AscendRTSApi,
    UINT32_MAX,
    _MODEL_SO_LIST,
)


@pytest.fixture(name="rts_api")
def _rts_api_fixture(mocker):
    mocker.patch.object(AscendRTSApi, "_load_runtime_so", return_value=None)
    api = AscendRTSApi()
    api.rtsdll = Mock()
    return api


def _write_addr_callback(*addrs):
    addr_iter = iter(addrs)

    def _cb(ptr_out, *_args):
        ctypes.cast(ptr_out, ctypes.POINTER(ctypes.c_void_p))[0] = next(addr_iter)
        return 0

    return _cb


def _create_simulator_tree(tmp_path, mode="pv", soc="Ascend910"):
    sim_root = tmp_path / "simulator"
    lib_dir = sim_root / soc / "lib"
    dump_dir = tmp_path / "dump"
    for directory in (lib_dir, sim_root / "common" / "data", dump_dir):
        directory.mkdir(parents=True)
    for so_name in _MODEL_SO_LIST[mode]:
        (lib_dir / so_name).write_bytes(b"")
    return sim_root, dump_dir


class TestMemoryValidation:
    @pytest.mark.parametrize("bad_value", [-1, -42, UINT32_MAX + 1, 1 << 40])
    def test_rejects_out_of_range_uint32(self, rts_api, bad_value):
        with pytest.raises(RuntimeError, match="out of uint32_t range"):
            rts_api.memset(ctypes.c_void_p(0x1000), 16, bad_value, 4)
        rts_api.rtsdll.rtMemset.assert_not_called()

    @pytest.mark.parametrize("bad_type", [True, False, "1", 1.5, None])
    def test_rejects_non_int_types(self, rts_api, bad_type):
        with pytest.raises(TypeError, match="expected int"):
            rts_api.memset(ctypes.c_void_p(0x1000), 16, bad_type, 4)
        rts_api.rtsdll.rtMemset.assert_not_called()

    @pytest.mark.parametrize(
        "operation, field, args",
        [
            ("malloc", "memory_size", {}),
            ("host_malloc", "memory_size", {}),
            (
                "memcpy",
                "memory_size",
                {"c_memory_p": None, "data": b"x", "data_size": 1},
            ),
            (
                "memcpy",
                "data_size",
                {"c_memory_p": None, "data": b"x", "memory_size": 1},
            ),
            ("memset", "memory_size", {"c_memory_p": None, "data": 0, "count": 1}),
            ("memset", "count", {"c_memory_p": None, "data": 0, "memory_size": 16}),
        ],
    )
    @pytest.mark.parametrize(
        "value, error",
        [
            (-1, ValueError),
            (1 << 64, ValueError),
            (True, TypeError),
            (1.5, TypeError),
            ("1", TypeError),
            (None, TypeError),
        ],
    )
    def test_rejects_invalid_byte_sizes(
        self, rts_api, operation, field, args, value, error
    ):
        with pytest.raises(error, match=f"{operation} {field}") as exc:
            getattr(rts_api, operation)(**args, **{field: value})
        if error is ValueError:
            assert str(exc.value) == (
                f"Invalid {operation} {field} value {value}, "
                "out of uint64_t range [0, 18446744073709551615]"
            )
        assert not rts_api.rtsdll.mock_calls

    @pytest.mark.parametrize("size", [0, (1 << 64) - 1])
    def test_uint64_size_boundaries(self, mocker, rts_api, size):
        dll = rts_api.rtsdll
        dll.rtMalloc.return_value = dll.rtMallocHost.return_value = 0
        dll.rtMemcpy.return_value = 0
        mocker.patch.object(rts_api_mod.secrets, "token_bytes", return_value=b"")
        rts_api.malloc(size)
        rts_api.host_malloc(size)
        assert dll.rtMalloc.call_args[0][1].value == size
        assert dll.rtMallocHost.call_args[0][1].value == size
        _, capacity, _, count, _ = dll.rtMemcpy.call_args[0]
        assert capacity.value == count.value == size

    def test_rejects_count_exceeding_capacity(self, rts_api):
        with pytest.raises(ValueError) as exc:
            rts_api.memset(ctypes.c_void_p(0x1000), 4, 0, 5)
        assert str(exc.value) == (
            "memset count 5 exceeds memory_size 4 in bytes; "
            "expected 0 <= count <= memory_size"
        )
        rts_api.rtsdll.rtMemset.assert_not_called()

    @pytest.mark.parametrize("size", [0, 1, (1 << 64) - 1])
    def test_accepts_full_byte_capacity(self, rts_api, size):
        rts_api.rtsdll.rtMemset.return_value = 0
        rts_api.memset(ctypes.c_void_p(0x1000), size, 1, size)
        _, capacity, _, count = rts_api.rtsdll.rtMemset.call_args[0]
        assert capacity.value == count.value == size

    @pytest.mark.parametrize("valid_value", [0, 1, 0x7FFFFFFF, UINT32_MAX])
    def test_accepts_uint32_boundaries(self, rts_api, valid_value):
        rts_api.rtsdll.rtMemset.return_value = 0
        assert rts_api.memset(ctypes.c_void_p(0x1000), 16, valid_value, 4) is None
        called_val = rts_api.rtsdll.rtMemset.call_args[0][2]
        assert isinstance(called_val, ctypes.c_uint32)
        assert called_val.value == valid_value


def _set_env(monkeypatch, key, value):
    if value is None:
        monkeypatch.delenv(key, raising=False)
    else:
        monkeypatch.setenv(key, value)


def _touch_so(directory):
    directory.mkdir(parents=True, exist_ok=True)
    so_file = directory / "libruntime.so"
    so_file.write_bytes(b"")
    return so_file


class TestEnvAndLibraryLoading:
    @pytest.mark.parametrize("ld_value", [None, "", "::"])
    def test_load_runtime_so_empty_env(self, monkeypatch, tmp_path, ld_value):
        _set_env(monkeypatch, "LD_LIBRARY_PATH", ld_value)
        missing = str(tmp_path / "missing" / "libruntime.so")
        monkeypatch.setattr(rts_api_mod, "DEFAULT_RUNTIME_SO_PATH", missing)
        with pytest.raises(RuntimeError, match="LD_LIBRARY_PATH is empty"):
            AscendRTSApi()

    def test_load_runtime_so_order_and_fallback(self, mocker, monkeypatch, tmp_path):
        empty_dir = tmp_path / "empty_lib"
        empty_dir.mkdir()
        custom_so = _touch_so(tmp_path / "custom_lib")
        default_so = _touch_so(tmp_path / "default_lib")
        monkeypatch.setattr(rts_api_mod, "DEFAULT_RUNTIME_SO_PATH", str(default_so))
        mock_cdll = mocker.patch("ctypes.CDLL", return_value=Mock())

        monkeypatch.setenv("LD_LIBRARY_PATH", ":%s:%s:" % (empty_dir, custom_so.parent))
        AscendRTSApi()
        assert mock_cdll.call_args[0][0] == str(custom_so)
        monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
        AscendRTSApi()
        assert mock_cdll.call_args[0][0] == str(default_so)

    @pytest.mark.parametrize(
        "orig_ld,orig_log,reset_err",
        [(None, None, None), ("/user/lib", "/user/log", RuntimeError("reset boom"))],
    )
    def test_simulator_env_restored(
        self, mocker, monkeypatch, tmp_path, orig_ld, orig_log, reset_err
    ):
        sim_root, dump_dir = _create_simulator_tree(tmp_path)
        _set_env(monkeypatch, "LD_LIBRARY_PATH", orig_ld)
        _set_env(monkeypatch, "CAMODEL_LOG_PATH", orig_log)
        fake_dll = Mock()
        fake_dll.rtDeviceReset.return_value = 0
        fake_dll.rtDeviceReset.side_effect = reset_err
        mocker.patch("ctypes.CDLL", return_value=fake_dll)

        api = AscendRTSApi("pv", "Ascend910", str(sim_root), str(dump_dir))
        assert not os.environ["LD_LIBRARY_PATH"].startswith(":")
        assert os.environ["CAMODEL_LOG_PATH"] == os.path.realpath(str(dump_dir))
        if reset_err is not None:
            with pytest.raises(RuntimeError, match="reset boom"):
                api.reset(0)
        else:
            api.reset(0)
        assert os.environ.get("LD_LIBRARY_PATH") == orig_ld
        assert os.environ.get("CAMODEL_LOG_PATH") == orig_log
        assert api._clear_env() is None

    @pytest.mark.parametrize(
        "dump_path, error", [(None, TypeError), ("/dump", KeyboardInterrupt)]
    )
    def test_env_rollback_on_interrupted_setup(
        self, mocker, monkeypatch, rts_api, dump_path, error
    ):
        monkeypatch.setenv("LD_LIBRARY_PATH", "/initial")
        monkeypatch.setenv("CAMODEL_LOG_PATH", "/original")
        mocker.patch("ctypes.CDLL", side_effect=KeyboardInterrupt)
        with pytest.raises(error):
            rts_api._dll_simulator_so(["runtime.so"], "/lib", dump_path)
        assert os.environ["LD_LIBRARY_PATH"] == "/initial"
        assert os.environ["CAMODEL_LOG_PATH"] == "/original"

    @pytest.mark.parametrize("fail_index", [2, 3])
    def test_dll_simulator_so_rollback(
        self, mocker, monkeypatch, tmp_path, rts_api, fail_index
    ):
        _set_env(monkeypatch, "LD_LIBRARY_PATH", None)
        _set_env(monkeypatch, "CAMODEL_LOG_PATH", None)
        so_list = ["first.so", "second.so", "third.so", "runtime.so"]
        loaded = [Mock() for _ in range(fail_index)]
        runtime = rts_api.rtsdll
        mocker.patch("ctypes.CDLL", side_effect=loaded + [OSError("load err")])
        with pytest.raises(RuntimeError, match=so_list[fail_index]):
            rts_api._dll_simulator_so(so_list, "/a:/b", str(tmp_path))
        assert "LD_LIBRARY_PATH" not in os.environ
        assert "CAMODEL_LOG_PATH" not in os.environ
        assert rts_api._simulator_dlls == loaded
        assert rts_api.rtsdll is runtime
        with pytest.raises(ValueError, match="cannot be empty"):
            rts_api._dll_simulator_so([], "/a:/b", str(tmp_path))
        rts_api._simulator_mode = "pv"
        assert rts_api._clear_env() is None


class TestContextAndKernelLifecycle:
    def test_destroy_context_updates_storage_and_active(self, rts_api):
        rts_api.device_id = 0
        rts_api.rtsdll.rtCtxCreate.side_effect = _write_addr_callback(0x1000, 0x2000)
        rts_api.rtsdll.rtCtxDestroy.return_value = 0

        ctx1 = rts_api.create_context("RT_CTX_NORMAL_MODE")
        ctx2 = rts_api.create_context("RT_CTX_NORMAL_MODE")
        rts_api.destroy_context(ctx1)
        assert rts_api.context is ctx2
        assert ctx1 not in rts_api.context_storage
        with pytest.raises(ValueError):
            rts_api.destroy_context(ctx1)
        with pytest.raises(ValueError):
            rts_api.set_context(ctx1)
        rts_api.destroy_context()
        assert rts_api.context is None
        assert rts_api.context_storage == []

    def test_context_errors_preserve_state_and_reject_null(self, mocker, rts_api):
        rts_api.device_id = 0
        mock_err = mocker.patch("ms_interface.utils.print_error_log")
        rts_api.context_storage = [None]
        with pytest.raises(ValueError):
            rts_api.destroy_context()
        rts_api.rtsdll.rtCtxDestroy.assert_not_called()

        rts_api.rtsdll.rtCtxCreate.return_value = 0x07070002
        with pytest.raises(RuntimeError, match="rtCtxCreate"):
            rts_api.create_context("RT_CTX_NORMAL_MODE")

        ctx = ctypes.c_void_p(0x3000)
        rts_api.context_storage = [ctx]
        rts_api.context = ctx
        rts_api.rtsdll.rtCtxDestroy.return_value = 0x07070003
        with pytest.raises(RuntimeError, match="rtCtxDestroy"):
            rts_api.destroy_context(ctypes.c_void_p(0x3000))
        assert mock_err.call_count == 2
        assert ctx in rts_api.context_storage
        assert rts_api.context is ctx

    @pytest.mark.parametrize("bad_handle", [None, 0x1000, "handle"])
    def test_unregister_binary_rejects_invalid_handle(self, rts_api, bad_handle):
        with pytest.raises(ValueError, match="ctypes.c_void_p"):
            rts_api.unregister_device_binary_kernel(bad_handle)
        rts_api.rtsdll.rtDevBinaryUnRegister.assert_not_called()

    def test_register_function_rejects_unknown_handle(self, rts_api):
        with pytest.raises(ValueError, match="kernel binary storage"):
            rts_api.register_function(ctypes.c_void_p(0x4000), "my_kernel", 0)
        rts_api.rtsdll.rtFunctionRegister.assert_not_called()
        assert not rts_api.kernel_name_storage

    def test_binary_kernel_lifecycle_and_error_retention(self, tmp_path, rts_api):
        kernel_file = tmp_path / "op.o"
        kernel_file.write_bytes(b"\x7fELFbinary")
        rts_api.rtsdll.rtDevBinaryRegister.side_effect = lambda _b, out: (
            _write_addr_callback(0x4000)(out)
        )
        rts_api.rtsdll.rtDevBinaryUnRegister.side_effect = [0x07080008, 0]

        handle = rts_api.register_device_binary_kernel(str(kernel_file))
        rts_api.rtsdll.rtFunctionRegister.side_effect = [1, 0]
        with pytest.raises(RuntimeError, match="my_kernel"):
            rts_api.register_function(handle, "my_kernel", 0)
        assert handle.value not in rts_api.kernel_name_storage
        ptr = rts_api.register_function(handle, "my_kernel", 0)
        assert rts_api.kernel_name_storage[handle.value] == [ptr]
        with pytest.raises(RuntimeError, match="rtDevBinaryUnRegister"):
            rts_api.unregister_device_binary_kernel(handle)
        assert handle.value in rts_api.kernel_binary_storage
        assert handle.value in rts_api.kernel_name_storage

        rts_api.unregister_device_binary_kernel(handle)
        assert handle.value not in rts_api.kernel_binary_storage
        assert handle.value not in rts_api.kernel_name_storage
        with pytest.raises(ValueError, match="kernel binary storage"):
            rts_api.unregister_device_binary_kernel(handle)


@pytest.mark.parametrize("code", [1, 0x07FF0001, 0x0701FFFF, 0x07070002])
def test_error_log_identifies_call_and_return_code(mocker, rts_api, code):
    log = mocker.patch("ms_interface.utils.print_error_log")
    rts_api.parse_error(ctypes.c_uint64(code), "rtMemcpy")
    log.assert_called_once()
    message = log.call_args[0][0]
    assert "rtMemcpy" in message and hex(code) in message


class TestMemoryLeakPrevention:
    def test_memcpy_rejects_invalid_source_before_dispatch(self, rts_api):
        with pytest.raises(TypeError, match="bytes or c_void_p"):
            rts_api.memcpy(ctypes.c_void_p(1), 4, "data", 4)
        rts_api.rtsdll.rtMemcpy.assert_not_called()

    def test_memcpy_retries_on_nonzero_and_recovers(self, mocker, rts_api):
        mocker.patch("time.sleep")
        rts_api.rtsdll.rtMemcpy.side_effect = [ctypes.c_uint64(1), 1, 0]
        assert rts_api.memcpy(ctypes.c_void_p(0x1000), 4, b"abcd", 4) is None
        assert rts_api.rtsdll.rtMemcpy.call_count == 3

    def test_malloc_frees_hbm_on_memcpy_nonzero(self, mocker, rts_api):
        mocker.patch("time.sleep")
        rts_api.rtsdll.rtMalloc.return_value = 0x0711000E
        with pytest.raises(RuntimeError, match="rtMalloc"):
            rts_api.malloc(64, "RT_MEMORY_HBM")
        rts_api.rtsdll.rtFree.assert_not_called()

        rts_api.rtsdll.rtMalloc.side_effect = _write_addr_callback(0x6000)
        rts_api.rtsdll.rtMemcpy.return_value = 0x0715000E
        rts_api.rtsdll.rtFree.return_value = 0
        with pytest.raises(RuntimeError, match="After three retries"):
            rts_api.malloc(32, "RT_MEMORY_HBM")
        rts_api.rtsdll.rtFree.assert_called_once()
        assert rts_api.rtsdll.rtFree.call_args[0][0].value == 0x6000

    def test_copy_bin_to_hbm_frees_hbm_on_memcpy_error(self, mocker, rts_api):
        hbm_ptr = ctypes.c_void_p(0x7000)
        mocker.patch.object(rts_api, "malloc", return_value=hbm_ptr)
        mocker.patch.object(rts_api, "memcpy", side_effect=RuntimeError("copy fail"))
        rts_api.rtsdll.rtFree.side_effect = OSError("free err")
        warn = mocker.patch("ms_interface.utils.print_warn_log")
        error = mocker.patch("ms_interface.utils.print_error_log")

        with pytest.raises(RuntimeError, match="copy fail"):
            rts_api.copy_bin_to_hbm(b"payload")
        rts_api.rtsdll.rtFree.assert_called_once_with(hbm_ptr)
        warn.assert_called_once_with(
            "Memory cleanup failed in copy_bin_to_hbm (rtFree): OSError: free err"
        )
        error.assert_not_called()

    @pytest.mark.parametrize(
        "operation, args, release, code",
        [
            ("malloc", (32,), "rtFree", 7),
            ("copy_bin_to_hbm", (b"payload",), "rtFree", ctypes.c_uint64(7)),
            ("get_data_from_hbm", (0x9000, 32), "rtFreeHost", ctypes.c_uint64(7)),
        ],
    )
    def test_cleanup_warns_on_nonzero_status(
        self, mocker, rts_api, operation, args, release, code
    ):
        dll = rts_api.rtsdll
        dll.rtMalloc.side_effect = dll.rtMallocHost.side_effect = _write_addr_callback(
            0x7000
        )
        if operation == "copy_bin_to_hbm":
            mocker.patch.object(rts_api, "malloc", return_value=ctypes.c_void_p(0x7000))
        free = getattr(dll, release)
        free.return_value = code
        mocker.patch.object(rts_api, "memcpy", side_effect=RuntimeError("copy failed"))
        warn = mocker.patch("ms_interface.utils.print_warn_log")
        error = mocker.patch("ms_interface.utils.print_error_log")
        with pytest.raises(RuntimeError, match="copy failed"):
            getattr(rts_api, operation)(*args)
        free.assert_called_once()
        assert free.call_args[0][0].value == 0x7000
        warn.assert_called_once_with(
            f"Memory cleanup failed in {operation} ({release}): rt_error=0x7"
        )
        error.assert_not_called()

    @pytest.mark.parametrize(
        "method, api", [("free", "rtFree"), ("host_free", "rtFreeHost")]
    )
    def test_direct_free_keeps_log_only_contract(self, mocker, rts_api, method, api):
        getattr(rts_api.rtsdll, api).return_value = 7
        error = mocker.patch("ms_interface.utils.print_error_log")
        assert getattr(rts_api, method)(ctypes.c_void_p(1)) is None
        error.assert_called_once()
        assert api in error.call_args[0][0] and "0x7" in error.call_args[0][0]

    def test_get_data_from_hbm_frees_host_on_errors(self, mocker, rts_api):
        mocker.patch("time.sleep")
        rts_api.rtsdll.rtMallocHost.return_value = 0x0711000E
        with pytest.raises(RuntimeError, match="rtMallocHost"):
            rts_api.get_data_from_hbm(ctypes.c_void_p(0x9000), 32)
        rts_api.rtsdll.rtFreeHost.assert_not_called()

        rts_api.rtsdll.rtMallocHost.side_effect = _write_addr_callback(0x8000, 0x8800)
        rts_api.rtsdll.rtMemcpy.return_value = 0x0715000E
        rts_api.rtsdll.rtFreeHost.return_value = 0
        with pytest.raises(RuntimeError, match="After three retries"):
            rts_api.get_data_from_hbm(ctypes.c_void_p(0x9000), 64)
        assert rts_api.rtsdll.rtFreeHost.call_args[0][0].value == 0x8000

        rts_api.rtsdll.rtMemcpy.return_value = 0
        mocker.patch("ctypes.string_at", side_effect=ValueError("bad read"))
        with pytest.raises(ValueError, match="bad read"):
            rts_api.get_data_from_hbm(ctypes.c_void_p(0x9000), 32)
        assert rts_api.rtsdll.rtFreeHost.call_count == 2
        assert rts_api.rtsdll.rtFreeHost.call_args[0][0].value == 0x8800
