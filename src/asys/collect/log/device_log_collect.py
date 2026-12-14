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
import itertools
import re

from common import FileOperate as f
from common import log_warning, log_error
from common.file_operate import MOVE_MODE
from collect.msnpureport_type_collect import merge_dir


__all__ = ["collect_device_logs"]

_TARGET_DICT = {
    "device-app": "application",
    "device-os": "system",
    "device-": "firmware",
    "event": "system",
}


def _list_dir_safe(dir_path):
    try:
        entries = f.list_dir(dir_path)
    except OSError as exc:
        log_warning("List {} failed: {}".format(dir_path, exc))
        return None
    if entries is False and os.path.exists(dir_path):
        log_warning("List {} failed: permission denied.".format(dir_path))
        return None
    return entries or []


def _collect_safe(collect_fn, source_path, target_path, mode):
    try:
        return bool(collect_fn(source_path, target_path, mode))
    except OSError as exc:
        log_warning("Collect {} to {} failed: {}".format(source_path, target_path, exc))
        return False


def _match_device_feature(name, feature):
    # The firmware dirs are exactly "device-<id>"; a plain startswith(feature)
    # would also capture device-app and device-os, archiving them twice.
    if feature == "device-":
        return re.fullmatch(r"device-\d+", name) is not None
    return name.startswith(feature)


def _build_device_target_base(output_root_dir, dev_os_id, feature, log_type):
    return os.path.join(
        output_root_dir,
        "dfx",
        "log",
        "device",
        dev_os_id,
        _TARGET_DICT[feature],
        log_type or "debug",
    )


def _collect_matched_device_dirs(device_type_path, target_base, device_dirs, feature):
    results = []
    for device_dir in device_dirs:
        if not _match_device_feature(device_dir, feature):
            continue
        device_source = os.path.join(device_type_path, device_dir)
        device_target = os.path.join(target_base, device_dir)
        results.append(
            _collect_safe(f.collect_dir, device_source, device_target, MOVE_MODE)
        )
    return all(results)


def _collect_device_type(slog_path, output_root_dir, dev_os_id, log_type, feature):
    device_type_path = os.path.join(slog_path, dev_os_id, log_type)
    device_dirs = _list_dir_safe(device_type_path)
    if device_dirs is None:
        return False
    if not device_dirs:
        return True
    target_base = _build_device_target_base(
        output_root_dir, dev_os_id, feature, log_type
    )
    return _collect_matched_device_dirs(
        device_type_path, target_base, device_dirs, feature
    )


def collect_device(source_root_dir, output_root_dir, log_types, feature):
    slog_path = os.path.join(source_root_dir, "slog")
    dev_os_dirs = _list_dir_safe(slog_path)
    if not dev_os_dirs:
        return False
    results = [
        _collect_device_type(slog_path, output_root_dir, dev_os_id, log_type, feature)
        for dev_os_id, log_type in itertools.product(dev_os_dirs, log_types)
    ]
    return all(results)


def collect_messages(source_root_dir, output_root_dir):
    message_dir = os.path.join(source_root_dir, "message")
    dev_os_dirs = _list_dir_safe(message_dir)
    if not dev_os_dirs:
        return False
    results = []
    for dev_os_id in dev_os_dirs:
        message_target = os.path.join(
            output_root_dir, "dfx", "log", "device", dev_os_id, "system", "message"
        )
        message_source = os.path.join(message_dir, dev_os_id)
        results.append(
            _collect_safe(f.collect_dir, message_source, message_target, MOVE_MODE)
        )
    return all(results)


def collect_stackcore(source_root_dir, output_root_dir):
    stackcore_source = os.path.join(source_root_dir, "stackcore")
    stackcore_target = os.path.join(output_root_dir, "dfx", "stackcore")
    return _collect_safe(f.collect_dir, stackcore_source, stackcore_target, MOVE_MODE)


def collect_system_info(source_root_dir, output_root_dir):
    # The full export (-f) also writes system_info (event_sched, tee, ...),
    # while the typed export (report -t 5) merges into the same dfx directory.
    # Both sources must coexist: merge recursively by name instead of letting
    # either side drop the other's sub-directories.
    system_info_source = os.path.join(source_root_dir, "system_info")
    if not f.check_valid_dir(system_info_source):
        return False
    system_info_target = os.path.join(output_root_dir, "dfx", "system_info")
    return merge_dir(system_info_source, system_info_target, "full_export")


def collect_bbox(source_root_dir, output_root_dir):
    bbox_source = os.path.join(source_root_dir, "hisi_logs")
    bbox_target = os.path.join(output_root_dir, "dfx", "bbox")
    return _collect_safe(f.collect_dir, bbox_source, bbox_target, MOVE_MODE)


def _is_same_or_subpath(child_path, parent_path):
    real_parent = os.path.realpath(parent_path)
    real_child = os.path.realpath(child_path)
    return real_child == real_parent or real_child.startswith(
        os.path.join(real_parent, "")
    )


def _cleanup_host_driver_dir(host_driver_path, host_driver_log_target):
    if _is_same_or_subpath(host_driver_log_target, host_driver_path):
        log_warning("Skip removing {}: target inside source.".format(host_driver_path))
        return
    try:
        # Remove atomically only when empty so files written concurrently are never lost.
        os.rmdir(host_driver_path)
    except OSError as exc:
        log_warning("Skip removing {}: {}".format(host_driver_path, exc))


def collect_host_driver(source_root_dir, output_root_dir):
    host_driver_path = os.path.join(source_root_dir, "slog", "host")
    host_driver_dirs = _list_dir_safe(host_driver_path)
    if not host_driver_dirs:
        return False
    host_driver_log_target = os.path.join(
        output_root_dir, "dfx", "log", "host", "driver"
    )
    results = [
        _collect_safe(
            f.collect_file_to_dir,
            os.path.join(host_driver_path, host_driver_log),
            host_driver_log_target,
            MOVE_MODE,
        )
        for host_driver_log in host_driver_dirs
    ]
    all_ok = all(results)
    if all_ok:
        _cleanup_host_driver_dir(host_driver_path, host_driver_log_target)
    return all_ok


def collect_slogd(source_root_dir, output_root_dir):
    slog_path = os.path.join(source_root_dir, "slog")
    slog_dirs = _list_dir_safe(slog_path)
    if not slog_dirs:
        return False
    results = []
    for slog_dir in slog_dirs:
        slogd_log_source = os.path.join(slog_path, slog_dir, "slogd")
        if f.check_dir(slogd_log_source):
            slogd_log_target = os.path.join(
                output_root_dir, "dfx", "log", "device", slog_dir, "slogd"
            )
            results.append(
                _collect_safe(
                    f.collect_dir, slogd_log_source, slogd_log_target, MOVE_MODE
                )
            )
    return all(results)


def collect_device_app(source_root_dir, output_root_dir):
    log_types = ["debug", "run", "security"]
    feature = "device-app"
    return collect_device(source_root_dir, output_root_dir, log_types, feature)


def collect_device_os(source_root_dir, output_root_dir):
    log_types = ["debug", "run", "security"]
    feature = "device-os"
    return collect_device(source_root_dir, output_root_dir, log_types, feature)


def collect_device_id(source_root_dir, output_root_dir):
    log_types = ["debug", "run", "security", ""]
    feature = "device-"
    return collect_device(source_root_dir, output_root_dir, log_types, feature)


def collect_event(source_root_dir, output_root_dir):
    log_types = ["run"]
    feature = "event"
    return collect_device(source_root_dir, output_root_dir, log_types, feature)


def _run_collector(collector, source_root_dir, output_root_dir, fail_msg):
    try:
        collected = collector(source_root_dir, output_root_dir)
    except Exception as exc:
        log_warning("{} Error: {}".format(fail_msg, exc))
        return False
    if not collected:
        log_warning(fail_msg)
        return False
    return True


def collect_device_logs(source_root_dir, output_root_dir):
    if not source_root_dir:
        log_error("msnpureport output directory is not specified.")
        return False
    collectors = (
        (collect_messages, "Collect device messages failed."),
        (collect_stackcore, "Collect device stackcore failed."),
        (collect_system_info, "Collect device system info failed."),
        (collect_bbox, "Collect device bbox failed."),
        (collect_host_driver, "Collect host driver log failed."),
        (collect_slogd, "Collect device slogd logs failed."),
        (collect_device_app, "Collect device device_app logs failed."),
        (collect_device_os, "Collect device device_os logs failed."),
        (collect_device_id, "Collect device device_id logs failed."),
        (collect_event, "Collect device event logs failed."),
    )
    results = [
        _run_collector(collector, source_root_dir, output_root_dir, fail_msg)
        for collector, fail_msg in collectors
    ]
    return all(results)
