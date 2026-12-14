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
import re

from params import ParamDict
from common import consts
from common import log_warning
from common import FileOperate as f
from common.file_operate import COPY_MODE
from common.path import get_log_conf_path

__all__ = ["collect_rc_logs"]


def _handle_empty_or_denied(dir_path, entries):
    if entries is False and os.path.exists(dir_path):
        log_warning("List {} failed: permission denied.".format(dir_path))
        return None
    log_warning("No files or dirs in {0}".format(dir_path))
    return []


def _list_dir_or_warn(dir_path):
    try:
        entries = f.list_dir(dir_path)
    except OSError as exc:
        log_warning("List {} failed: {}".format(dir_path, exc))
        return None
    if not entries:
        return _handle_empty_or_denied(dir_path, entries)
    return entries


def _collect_safe(collect_fn, source_path, target_path, mode):
    try:
        return bool(collect_fn(source_path, target_path, mode))
    except OSError as exc:
        log_warning("Collect {} to {} failed: {}".format(source_path, target_path, exc))
        return False


def collect_messages(output_root_dir):
    message_root_dir = os.path.join(os.sep, "var", "log")
    message_file_name = (
        "syslog"
        if f.check_file(os.path.join(message_root_dir, "syslog"))
        else "messages"
    )
    message_source = os.path.join(message_root_dir, message_file_name)
    message_target = os.path.join(output_root_dir, "dfx", "log", "message")
    return _collect_safe(
        f.collect_file_to_dir, message_source, message_target, COPY_MODE
    )


def _resolve_stackcore_target(stackcore_path, coredump_path, stackcore_target):
    norm_root = os.path.normpath(coredump_path)
    norm_path = os.path.normpath(stackcore_path)
    if norm_path == norm_root:
        return stackcore_target
    if norm_path.startswith(os.path.join(norm_root, "")):
        return os.path.join(stackcore_target, os.path.relpath(norm_path, norm_root))
    return stackcore_target


def _should_collect_stackcore(stackcore_file, is_launch, task_pid):
    if not is_launch:
        return True
    if task_pid is None:
        return False
    return ".{}.".format(task_pid) in stackcore_file


def _collect_stackcore_dir(
    stackcore_path, stackcore_files, coredump_path, stackcore_target, task_context
):
    is_launch, task_pid = task_context
    target_dir = _resolve_stackcore_target(
        stackcore_path, coredump_path, stackcore_target
    )
    results = []
    for stackcore_file in stackcore_files:
        if not _should_collect_stackcore(stackcore_file, is_launch, task_pid):
            continue
        source_file = os.path.join(stackcore_path, stackcore_file)
        results.append(
            _collect_safe(f.collect_file_to_dir, source_file, target_dir, COPY_MODE)
        )
    return all(results)


def collect_stackcore(output_root_dir):
    coredump_path = os.path.join(os.sep, "var", "log", "npu", "coredump")
    stackcore_target = os.path.join(output_root_dir, "dfx", "stackcore")
    if not _list_dir_or_warn(coredump_path):
        return False
    task_context = (
        ParamDict().get_command() == consts.launch_cmd,
        ParamDict().get_task_pid(),
    )
    results = [
        _collect_stackcore_dir(
            stackcore_path,
            stackcore_files,
            coredump_path,
            stackcore_target,
            task_context,
        )
        for stackcore_path, _, stackcore_files in os.walk(coredump_path)
    ]
    return all(results)


def collect_install(output_root_dir):
    install_source = os.path.join(
        os.sep, "var", "log", "ascend_seclog", "ascend_install.log"
    )
    install_target = os.path.join(output_root_dir, "dfx", "log", "install")
    return _collect_safe(
        f.collect_file_to_dir, install_source, install_target, COPY_MODE
    )


def collect_bbox(output_root_dir):
    bbox_source = get_log_conf_path("bbox")
    bbox_target = os.path.join(output_root_dir, "dfx", "bbox")
    return _collect_safe(f.collect_dir, bbox_source, bbox_target, COPY_MODE)


def _is_device_app_dir(name, task_pid):
    # collect: task_pid is None, take every device-app dir; launch:
    # task_pid is the subprocess pid, take exactly "device-app-<pid>".
    if task_pid is None:
        return name.startswith("device-app")
    return name == "device-app-{}".format(task_pid)


def _resolve_device_os_target(output_root_dir, log_type, dir_name, task_pid):
    if dir_name == "device-os":
        return os.path.join(output_root_dir, "dfx", "log", "system", log_type, dir_name)
    if _is_device_app_dir(dir_name, task_pid):
        return os.path.join(output_root_dir, "dfx", "log", "cann", log_type, dir_name)
    return None


def _collect_device_os_dirs(
    dev_os_path, device_os_dirs, output_root_dir, log_type, task_pid
):
    results = []
    for dir_name in device_os_dirs:
        target_dir = _resolve_device_os_target(
            output_root_dir, log_type, dir_name, task_pid
        )
        if target_dir is None:
            continue
        source_dir = os.path.join(dev_os_path, dir_name)
        results.append(_collect_safe(f.collect_dir, source_dir, target_dir, COPY_MODE))
    return all(results)


def _collect_device_os_type(slog_path, output_root_dir, log_type, task_pid):
    dev_os_path = os.path.join(slog_path, log_type)
    device_os_dirs = _list_dir_or_warn(dev_os_path)
    if device_os_dirs is None:
        return False
    if not device_os_dirs:
        return None
    return _collect_device_os_dirs(
        dev_os_path, device_os_dirs, output_root_dir, log_type, task_pid
    )


def collect_device_os(slog_path, output_root_dir):
    task_pid = ParamDict().get_task_pid()
    present_results = []
    for log_type in ("debug", "run", "security"):
        result = _collect_device_os_type(slog_path, output_root_dir, log_type, task_pid)
        if result is not None:
            present_results.append(result)
    if not present_results:
        return False
    return all(present_results)


def collect_device_id(slog_path, output_root_dir):
    dev_os_dirs = _list_dir_or_warn(slog_path)
    if not dev_os_dirs:
        return False
    results = []
    for dev_os_id in dev_os_dirs:
        # The firmware dirs are exactly "device-<id>"; a plain substring check
        # would also capture device-os, archiving it twice (firmware + system).
        if not re.fullmatch(r"device-\d+", dev_os_id):
            continue
        device_id_log_source = os.path.join(slog_path, dev_os_id)
        device_id_log_target = os.path.join(
            output_root_dir, "dfx", "log", "firmware", dev_os_id
        )
        results.append(
            _collect_safe(
                f.collect_dir, device_id_log_source, device_id_log_target, COPY_MODE
            )
        )
    return all(results)


def _run_rc_collector(collector, args, fail_msg):
    try:
        collected = collector(*args)
    except Exception as exc:
        log_warning("{} Error: {}".format(fail_msg, exc))
        return
    if not collected:
        log_warning(fail_msg)


def _get_slog_path_safe():
    try:
        slog_path = get_log_conf_path("slog")
    except Exception as exc:
        log_warning("Get slog path failed: {}".format(exc))
        return None
    return slog_path or None


def collect_rc_logs(output_root_dir):
    root_collectors = (
        (collect_messages, "Collect messages logs failed."),
        (collect_install, "Collect install logs failed."),
        (collect_bbox, "Collect bbox logs failed."),
        (collect_stackcore, "Collect stackcore logs failed."),
    )
    for func, fail_msg in root_collectors:
        _run_rc_collector(func, (output_root_dir,), fail_msg)

    slog_path = _get_slog_path_safe()
    if slog_path is None:
        log_warning("Skip device slog collection because slog path is unavailable.")
        return
    slog_collectors = (
        (collect_device_os, "Collect device device_os logs failed."),
        (collect_device_id, "Collect device device_id logs failed."),
    )
    for func, fail_msg in slog_collectors:
        _run_rc_collector(func, (slog_path, output_root_dir), fail_msg)
