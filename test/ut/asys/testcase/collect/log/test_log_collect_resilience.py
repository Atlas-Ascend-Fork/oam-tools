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

import os
import shutil

import pytest

from collect.log import device_log_collect as dlc
from collect.log import rc_log_collect as rlc
from common import FileOperate, consts

COREDUMP_ROOT = "/var/log/npu/coredump"


def _touch(path, text="log"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _always_ok(_source, _target, _mode):
    return True


def _fault_collect(fail_token, err_token, visited, real_fn=_always_ok):
    def _wrapped(source, target, mode):
        visited.append((source, target))
        if fail_token in source:
            return False
        if err_token in source:
            raise shutil.Error("simulated io error")
        return real_fn(source, target, mode)

    return _wrapped


def _record_call(order, entry, outcome=True):
    def _stub(*_args):
        order.append(entry)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return _stub


class TestDeviceLogCollectResilience:
    def test_collect_device_no_short_circuit(self, mocker):
        visited = []
        mocker.patch(
            "common.FileOperate.list_dir",
            side_effect=lambda p: (
                ["dev-os-0", "dev-os-1"]
                if p.endswith("slog")
                else ["device-0", "device-1", "device-os"]
            ),
        )
        mocker.patch(
            "common.FileOperate.collect_dir",
            side_effect=_fault_collect(
                "dev-os-0/debug/device-0", "dev-os-0/debug/device-1", visited
            ),
        )

        assert dlc.collect_device("/src", "/out", ["debug", "run"], "device-") is False
        assert len(visited) == 8
        assert all("device-os" not in src for src, _ in visited)

    def test_collect_messages_and_slogd_no_short_circuit(self, tmp_path, mocker):
        src, out = tmp_path / "export", tmp_path / "out"
        for dev_id in ("dev-os-0", "dev-os-1", "dev-os-2"):
            _touch(src / "message" / dev_id / "m.log", dev_id)
        _touch(src / "slog/dev-os-0/slogd/s0.log", "s0")
        (src / "slog/dev-os-1").mkdir(parents=True)
        _touch(src / "slog/dev-os-2/slogd/s2.log", "s2")
        mocker.patch(
            "common.FileOperate.collect_dir",
            side_effect=_fault_collect(
                "dev-os-0", "dev-os-1", [], FileOperate.collect_dir
            ),
        )

        assert dlc.collect_messages(str(src), str(out)) is False
        assert (out / "dfx/log/device/dev-os-2/system/message/m.log").is_file()
        assert dlc.collect_slogd(str(src), str(out)) is False
        assert (out / "dfx/log/device/dev-os-2/slogd/s2.log").is_file()

    def test_collect_host_driver_preserves_dirs_on_failure(self, tmp_path, mocker):
        src, out = tmp_path / "export", tmp_path / "out"
        host_dir = src / "slog/host"
        _touch(host_dir / "a_fail.log", "fail")
        _touch(host_dir / "b_ok.log", "ok")
        existing = out / "dfx/log/host/driver/existing.log"
        _touch(existing, "keep")
        mocker.patch(
            "common.FileOperate.collect_file_to_dir",
            side_effect=_fault_collect(
                "NEVER", "a_fail.log", [], FileOperate.collect_file_to_dir
            ),
        )

        assert dlc.collect_host_driver(str(src), str(out)) is False
        assert (out / "dfx/log/host/driver/b_ok.log").is_file()
        assert existing.read_text(encoding="utf-8") == "keep"
        assert (host_dir / "a_fail.log").is_file()

    def test_collect_host_driver_cleanup_guards(self, tmp_path, mocker, caplog):
        src, out = tmp_path / "export", tmp_path / "out"
        host_dir = src / "slog/host"
        _touch(host_dir / "h1.log", "h1")
        assert dlc.collect_host_driver(str(src), str(out)) is True
        assert (out / "dfx/log/host/driver/h1.log").is_file()
        assert not host_dir.exists()

        nested_host = tmp_path / "nested/slog/host"
        _touch(nested_host / "h2.log", "h2")
        assert dlc.collect_host_driver(str(tmp_path / "nested"), str(nested_host))
        assert (nested_host / "dfx/log/host/driver/h2.log").is_file()
        assert "target inside source" in caplog.text

        rem_host = tmp_path / "rem/slog/host"
        _touch(rem_host / "h3.log", "h3")
        rm_spy = mocker.spy(FileOperate, "remove_dir")
        mocker.patch("common.FileOperate.collect_file_to_dir", return_value=True)
        assert dlc.collect_host_driver(str(tmp_path / "rem"), str(out)) is True
        assert (rem_host / "h3.log").is_file()
        assert rm_spy.call_count == 0

    def test_collect_device_logs_dispatch_isolates_errors(self, mocker, caplog):
        assert dlc.collect_device_logs("", "/out") is False
        ran = []
        outcomes = {"collect_messages": RuntimeError("boom"), "collect_bbox": False}
        names = (
            "collect_messages collect_stackcore collect_system_info collect_bbox "
            "collect_host_driver collect_slogd collect_device_app collect_device_os "
            "collect_device_id collect_event"
        ).split()
        for name in names:
            outcome = outcomes.get(name, True)
            mocker.patch.object(dlc, name, side_effect=_record_call(ran, name, outcome))

        assert dlc.collect_device_logs("/src", "/out") is False
        assert ran == names
        assert "Collect device messages failed." in caplog.text
        assert "Collect device bbox failed." in caplog.text


class TestRcLogCollectResilience:
    @pytest.mark.parametrize(
        "walk_path,root,suffix",
        [
            (COREDUMP_ROOT, COREDUMP_ROOT, ""),
            (COREDUMP_ROOT + "/dev0", COREDUMP_ROOT + "/", "dev0"),
            (
                COREDUMP_ROOT + "/nested" + COREDUMP_ROOT + "/sub",
                COREDUMP_ROOT,
                "nested/var/log/npu/coredump/sub",
            ),
            (COREDUMP_ROOT + "_bak/dev0", COREDUMP_ROOT, ""),
            ("/unrelated/scripts", COREDUMP_ROOT, ""),
        ],
    )
    def test_resolve_stackcore_target(self, walk_path, root, suffix):
        base = os.path.join("/out", "dfx", "stackcore")
        expected = os.path.join(base, suffix) if suffix else base
        assert rlc._resolve_stackcore_target(walk_path, root, base) == expected

    def test_collect_stackcore_no_short_circuit_and_pid_filter(self, mocker):
        visited = []
        nested_src = COREDUMP_ROOT + "/nested" + COREDUMP_ROOT + "/sub"
        mocker.patch("common.FileOperate.list_dir", return_value=["c1.bin"])
        mocker.patch(
            "os.walk",
            return_value=[
                (COREDUMP_ROOT, ["nested"], ["c1.bin", "c2.bin"]),
                (nested_src, [], ["c3.bin", "c4.bin"]),
            ],
        )
        mocker.patch(
            "common.FileOperate.collect_file_to_dir",
            side_effect=_fault_collect("c1.bin", "c3.bin", visited),
        )
        mocker.patch("params.ParamDict.get_command", return_value="collect")
        assert rlc.collect_stackcore("/out") is False
        assert len(visited) == 4
        assert visited[3][1] == "/out/dfx/stackcore/nested/var/log/npu/coredump/sub"

        launch_visited = []
        mocker.patch(
            "os.walk",
            return_value=[(COREDUMP_ROOT, [], ["a.42.c", "b.99.c", "c.42.c"])],
        )
        mocker.patch(
            "common.FileOperate.collect_file_to_dir",
            side_effect=_fault_collect("a.42.c", "NEVER", launch_visited),
        )
        mocker.patch("params.ParamDict.get_command", return_value=consts.launch_cmd)
        mocker.patch("params.ParamDict.get_task_pid", return_value=42)
        assert rlc.collect_stackcore("/out") is False
        assert [os.path.basename(s) for s, _ in launch_visited] == ["a.42.c", "c.42.c"]

    @pytest.mark.parametrize("empty_debug", [False, True])
    def test_collect_device_os_skips_missing_or_empty_debug(
        self, tmp_path, mocker, caplog, empty_debug
    ):
        slog, out = tmp_path / "slog", tmp_path / "out"
        if empty_debug:
            (slog / "debug").mkdir(parents=True)
        _touch(slog / "run/device-os/r.log", "r")
        _touch(slog / "run/device-app-100/a.log", "a")
        _touch(slog / "security/device-os/s.log", "s")
        mocker.patch("params.ParamDict.get_task_pid", return_value=None)

        assert rlc.collect_device_os(str(slog), str(out)) is True
        assert "No files or dirs in" in caplog.text
        assert (out / "dfx/log/system/run/device-os/r.log").is_file()
        assert (out / "dfx/log/cann/run/device-app-100/a.log").is_file()
        assert (out / "dfx/log/system/security/device-os/s.log").is_file()

    def test_collect_device_os_no_short_circuit_and_all_missing(self, tmp_path, mocker):
        assert rlc.collect_device_os(str(tmp_path / "none"), str(tmp_path)) is False
        visited = []
        listing = {
            "/slog/debug": ["device-os", "device-app-1", "device-app-2"],
            "/slog/run": ["device-os"],
        }
        mocker.patch("params.ParamDict.get_task_pid", return_value=None)
        mocker.patch(
            "common.FileOperate.list_dir", side_effect=lambda p: listing.get(p, [])
        )
        mocker.patch(
            "common.FileOperate.collect_dir",
            side_effect=_fault_collect("debug/device-os", "device-app-1", visited),
        )
        assert rlc.collect_device_os("/slog", "/out") is False
        assert len(visited) == 4

    def test_collect_device_id_no_short_circuit(self, tmp_path, mocker):
        slog, out = tmp_path / "slog", tmp_path / "out"
        for name in ("device-0", "device-os", "device-1", "device-2"):
            _touch(slog / name / "fw.log", name)
        mocker.patch(
            "common.FileOperate.collect_dir",
            side_effect=_fault_collect(
                "device-0", "device-1", [], FileOperate.collect_dir
            ),
        )

        assert rlc.collect_device_id(str(slog), str(out)) is False
        assert (out / "dfx/log/firmware/device-2/fw.log").is_file()
        assert not (out / "dfx/log/firmware/device-os").exists()

    def test_collect_rc_logs_returns_none_and_isolates_errors(
        self, tmp_path, mocker, caplog
    ):
        order = []
        outcomes = {"collect_messages": RuntimeError("boom"), "collect_install": False}
        names = (
            "collect_messages collect_install collect_bbox "
            "collect_stackcore collect_device_os collect_device_id"
        ).split()
        for name in names:
            outcome = outcomes.get(name, True)
            mocker.patch.object(
                rlc, name, side_effect=_record_call(order, name, outcome)
            )
        mocker.patch.object(rlc, "get_log_conf_path", return_value="/var/log/npu/slog")

        assert rlc.collect_rc_logs(str(tmp_path)) is None
        assert order == names
        assert "Collect messages logs failed." in caplog.text
        assert "Collect install logs failed." in caplog.text

    def test_collect_rc_logs_skips_slog_on_conf_error_without_copying_cwd(
        self, tmp_path, monkeypatch, mocker, caplog
    ):
        cwd = tmp_path / "cwd"
        out = tmp_path / "out"
        for sub in ("debug", "run", "security"):
            _touch(cwd / sub / "device-os" / "x.log", sub)
        monkeypatch.chdir(cwd)
        for name in (
            "collect_messages",
            "collect_install",
            "collect_bbox",
            "collect_stackcore",
        ):
            mocker.patch.object(rlc, name, return_value=True)
        mocker.patch.object(rlc, "get_log_conf_path", side_effect=OSError("no conf"))

        assert rlc.collect_rc_logs(str(out)) is None
        assert not (out / "dfx" / "log" / "system").exists()
        assert not (out / "dfx" / "log" / "firmware").exists()
        assert "Get slog path failed" in caplog.text
        assert "Skip device slog collection" in caplog.text

    def test_list_dir_permission_denied_fails_rc_and_device(
        self, tmp_path, mocker, caplog
    ):
        slog, out = tmp_path / "slog", tmp_path / "out"
        (slog / "debug").mkdir(parents=True)
        _touch(slog / "run/device-os/r.log", "r")
        orig_list_dir = FileOperate.list_dir
        mocker.patch("params.ParamDict.get_task_pid", return_value=None)
        mocker.patch(
            "common.FileOperate.list_dir",
            side_effect=lambda p: False
            if p == str(slog / "debug")
            else orig_list_dir(p),
        )
        assert rlc.collect_device_os(str(slog), str(out)) is False
        assert (out / "dfx/log/system/run/device-os/r.log").is_file()
        assert "permission denied" in caplog.text

        dev_debug = tmp_path / "dev0" / "debug"
        dev_debug.mkdir(parents=True)
        mocker.patch("common.FileOperate.list_dir", return_value=False)
        assert (
            dlc._collect_device_type(
                str(tmp_path), str(out), "dev0", "debug", "device-os"
            )
            is False
        )
        mocker.patch(
            "common.FileOperate.list_dir", side_effect=PermissionError("denied")
        )
        assert (
            dlc._collect_device_type(
                str(tmp_path), str(out), "dev0", "debug", "device-os"
            )
            is False
        )
