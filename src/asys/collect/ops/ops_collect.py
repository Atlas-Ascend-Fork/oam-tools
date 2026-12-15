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

import json
import os
import re
import shutil
import subprocess

from params import ParamDict
from common import consts
from common import log_debug, log_info, log_warning
from common.const import CMD_TIMEOUT
from common import FileOperate as f
from common.file_operate import COPY_MODE, MOVE_MODE
from drv import EnvVarName

__all__ = ["collect_ops"]

GREP = shutil.which("grep") or "/bin/grep"

_ERROR_MSG_PATTERN = (
    "Aicore kernel execute failed|AI Core kernel execution failed|"
    "fftsplus task execute failed"
)
_STATIC_KERNEL_RE = re.compile(
    r" stream_id=\d+,.*?task_id=\d+,.*?fault kernel_name=.*?,.*?"
    r" fault kernel info ext=(.*?),"
)
_DYNAMIC_KERNEL_RE = re.compile(
    r" stream_id=\d+,.*?task_id=\d+,.*?fault kernel_name=(.*?),"
)
_IGNORED_SCAN_DIRS = frozenset((".git", ".svn", ".hg", "__pycache__"))
_OPP_SKIP_DIRS = _IGNORED_SCAN_DIRS | frozenset(
    "config debug_kernel docs framework fusion_pass "
    "include lib64 op_proto op_tiling script".split()
)


def _grep_lines(pattern, path):
    """grep -inrE pattern path, return matching lines (list)."""
    try:
        ret = subprocess.run(
            [GREP, "-inrE", pattern, path],
            shell=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            check=False,
            timeout=CMD_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        log_debug(f"Run grep for '{pattern}' timed out after {CMD_TIMEOUT}s")
        return []
    except OSError as error:
        log_debug(f"Run grep for '{pattern}' failed, {error}")
        return []
    return ret.stdout.splitlines(keepends=True)


def get_sk_kernel_name(plog):
    """
    Obtains kernelName from the SuperKernel scenario marker print in plog.
    """
    sk_marker = "Begin to dump callback exception"
    sk_lines = _grep_lines(sk_marker, plog)
    if not sk_lines:
        return None
    sk_regexp = r"kernelName=([^\n]*?)\.\s*$"
    for line in sk_lines:
        sk_ret = re.findall(sk_regexp, line.strip())
        if sk_ret:
            return sk_ret[0]
    return None


def is_sk_scenario(output_root_path):
    """
    Determine whether the current scenario is SK (super kernel) by the marker
    print in plog. SK is judged by the marker only, independent of whether the
    device-side files are generated.
    """
    sk_marker = "Begin to dump callback exception"
    run_plog = os.path.join(
        output_root_path, "dfx", "log", "host", "cann", "run", "plog"
    )
    debug_plog = os.path.join(
        output_root_path, "dfx", "log", "host", "cann", "debug", "plog"
    )
    for plog in [run_plog, debug_plog]:
        if not f.check_dir(plog):
            continue
        cmd_ret = _grep_lines(sk_marker, plog)
        if cmd_ret:
            return True
    return False


def _append_unique(items, seen, value):
    if value and value not in seen:
        seen.add(value)
        items.append(value)


def _normalize_path(path):
    return os.path.normcase(os.path.realpath(path)) if path else ""


def _is_same_or_subpath(child_path, parent_path):
    if not child_path or not parent_path:
        return False
    try:
        return os.path.commonpath([parent_path, child_path]) == parent_path
    except ValueError:
        return False


def _is_excluded_path(norm_path, excluded_norms):
    return any(_is_same_or_subpath(norm_path, ex) for ex in excluded_norms)


def _keep_walk_dir(path_norm, dir_name, excluded_norms, skip_names):
    if dir_name in skip_names:
        return False
    subdir_norm = os.path.normpath(os.path.join(path_norm, os.path.normcase(dir_name)))
    return not _is_excluded_path(subdir_norm, excluded_norms)


def _prune_walk_dirs(path, dirs, excluded_norms, skip_names):
    if not dirs:
        return
    path_norm = _normalize_path(path)
    dirs[:] = [
        d for d in dirs if _keep_walk_dir(path_norm, d, excluded_norms, skip_names)
    ]


def _match_kernel_candidate(regexp, line):
    match = regexp.search(line)
    if not match:
        return None
    candidate = match.group(1).strip()
    if not candidate or candidate.lower() == "none":
        return None
    return candidate.replace("_mix_aic", "").replace("_mix_aiv", "")


def _extract_kernel_name_from_line(line):
    for regexp in (_STATIC_KERNEL_RE, _DYNAMIC_KERNEL_RE):
        kernel_name = _match_kernel_candidate(regexp, line)
        if kernel_name:
            return kernel_name
    return None


def _collect_plog_kernel_names(plog):
    sk_kernel_name = get_sk_kernel_name(plog)
    if sk_kernel_name:
        return [sk_kernel_name]
    names = []
    seen = set()
    for line in _grep_lines(_ERROR_MSG_PATTERN, plog):
        _append_unique(names, seen, _extract_kernel_name_from_line(line))
    return names


def get_fault_kernel_names(output_root_path):
    """
    Obtain all fault kernel names from plog in order without duplicates.
    """
    plog_dirs = (
        os.path.join(output_root_path, "dfx", "log", "host", "cann", "run", "plog"),
        os.path.join(output_root_path, "dfx", "log", "host", "cann", "debug", "plog"),
    )
    names = []
    seen = set()
    for plog in plog_dirs:
        if not f.check_dir(plog):
            continue
        for kernel_name in _collect_plog_kernel_names(plog):
            _append_unique(names, seen, kernel_name)
    return names


def get_fault_kernel_name(output_root_path):
    """
    Obtains fault_kernel_name from plog.
    """
    names = get_fault_kernel_names(output_root_path)
    return names[0] if names else None


_DEFAULT_GET_FAULT_KERNEL_NAME = get_fault_kernel_name


def _read_json_text(file_path):
    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as json_file:
            return json_file.read()
    except OSError as error:
        log_debug(f"Failed to load the '{file_path}', {error}")
        return None


def _extract_kernel_list_names(kernel_list):
    if not isinstance(kernel_list, list):
        return []
    return [
        kernel.get("kernelName") for kernel in kernel_list if isinstance(kernel, dict)
    ]


def _nonempty_str_names(raw_names):
    return [name for name in raw_names if isinstance(name, str) and name]


def _parse_kernel_names_from_text(raw_text, file_path):
    try:
        dict_obj = json.loads(raw_text)
    except (ValueError, TypeError) as error:
        log_debug(f"Failed to load the '{file_path}', {error}")
        return []
    if not isinstance(dict_obj, dict):
        return []
    raw_names = [
        dict_obj.get("binFileName"),
        dict_obj.get("kernelName"),
    ] + _extract_kernel_list_names(dict_obj.get("kernelList"))
    return _nonempty_str_names(raw_names)


def get_all_kernel_name_from_file(file_path):
    """
    read JSON file and check whether they contain kernel_name.
    """
    raw_text = _read_json_text(file_path)
    if raw_text is None:
        return []
    return _parse_kernel_names_from_text(raw_text, file_path)


def _match_kernels_in_json_file(file_path, kernel_names):
    # Pre-filter raw text to skip JSON deserialization for unrelated files.
    raw_text = _read_json_text(file_path)
    if not raw_text or not any(name in raw_text for name in kernel_names):
        return []
    file_kernels = set(_parse_kernel_names_from_text(raw_text, file_path))
    return list(file_kernels.intersection(kernel_names))


def _collect_matched_file_pair(file_path, collect_files, seen_files):
    _append_unique(collect_files, seen_files, file_path)
    o_file_path = file_path[:-5] + ".o" if file_path.endswith(".json") else ""
    if o_file_path and os.path.isfile(o_file_path):
        _append_unique(collect_files, seen_files, o_file_path)


def _scan_dir_json_files(path, files, kernel_names, collect_files, seen_files):
    matched = set()
    for file_name in files:
        if not file_name.endswith(".json"):
            continue
        file_path = os.path.join(path, file_name)
        file_matches = _match_kernels_in_json_file(file_path, kernel_names)
        if file_matches:
            matched.update(file_matches)
            _collect_matched_file_pair(file_path, collect_files, seen_files)
    return matched


def _valid_dirs_from_parts(raw_path):
    return [part for part in raw_path.split(os.pathsep) if part and f.check_dir(part)]


def _split_raw_candidate(raw_path):
    if not isinstance(raw_path, str):
        return []
    if f.check_dir(raw_path):
        return [raw_path]
    if os.pathsep in raw_path:
        return _valid_dirs_from_parts(raw_path)
    return []


def _resolve_opp_roots(env_var):
    if env_var.opp_path:
        return [env_var.opp_path]
    raw_opp = os.getenv("ASCEND_OPP_PATH", "")
    return _valid_dirs_from_parts(raw_opp) if os.pathsep in raw_opp else []


def _is_opp_root_path(collect_path, opp_norms=None):
    if opp_norms is None:
        opp_norms = frozenset(map(_normalize_path, _resolve_opp_roots(EnvVarName())))
    return _normalize_path(collect_path) in opp_norms


def _kernel_dir_policy(is_opp_root, path):
    skip_dir = is_opp_root and "kernel" not in path.replace("\\", "/").split("/")
    return skip_dir, (_OPP_SKIP_DIRS if skip_dir else _IGNORED_SCAN_DIRS)


def _scan_kernel_files_with_matches(
    collect_path, kernel_names, excluded_norms=(), opp_norms=None
):
    collect_files = []
    matched_kernels = set()
    seen_files = set()
    is_opp_root = _is_opp_root_path(collect_path, opp_norms)
    for path, dirs, files in os.walk(collect_path):
        skip_dir, skip_names = _kernel_dir_policy(is_opp_root, path)
        _prune_walk_dirs(path, dirs, excluded_norms, skip_names)
        if not skip_dir:
            matched_kernels.update(
                _scan_dir_json_files(
                    path, files, kernel_names, collect_files, seen_files
                )
            )
    return collect_files, matched_kernels


def get_fault_kernel_name_files(collect_path, kernel_name):
    """
    Obtain the .o.json file corresponding to fault_kernel_name.
    """
    if not isinstance(kernel_name, str) or not kernel_name:
        return []
    collect_files, _ = _scan_kernel_files_with_matches(collect_path, (kernel_name,))
    return collect_files


def collect_op_files(ops_res, target_dir, mode=COPY_MODE):
    """
    Collect the .o.json file corresponding to fault_kernel_name.
    """
    ret = True
    for file_path in ops_res:
        op_file_ret = f.collect_file_to_dir(file_path, target_dir, mode)
        ret = ret and op_file_ret
    return ret


def collect_ops_from_dump(output_root_path):
    """
    Collect ops files from the dump directory.
    """
    target_dir = os.path.join(output_root_path, "dfx", "ops")
    dump_path = os.path.join(output_root_path, "dfx", "data-dump")
    if not f.check_dir(dump_path):
        return False
    ops_files = []
    for path, _, files in os.walk(dump_path):
        for file in files:
            if file.endswith(".o") or file.endswith(".json"):
                ops_files.append(os.path.join(path, file))
    if ops_files:
        return collect_op_files(ops_files, target_dir, MOVE_MODE)

    return False


def _is_disjoint_target(output_norm, target_norm):
    if not target_norm:
        return False
    return not _is_same_or_subpath(
        output_norm, target_norm
    ) and not _is_same_or_subpath(target_norm, output_norm)


def _build_excluded_paths(output_root_path, ops_target_dir):
    output_norm = _normalize_path(output_root_path)
    target_norm = _normalize_path(ops_target_dir)
    excluded = [output_norm] if output_norm else []
    if _is_disjoint_target(output_norm, target_norm):
        excluded.append(target_norm)
    return excluded


def _root_covers_path(kept_norm, cand_norm, opp_norms):
    if cand_norm == kept_norm:
        return True
    if not _is_same_or_subpath(cand_norm, kept_norm):
        return False
    return kept_norm not in opp_norms or "kernel" in cand_norm.replace("\\", "/").split(
        "/"
    )


def _add_candidate_root(path, kept_paths, kept_norms, excluded_norms, opp_norms):
    norm_path = _normalize_path(path)
    if _is_excluded_path(norm_path, excluded_norms):
        return
    if any(_root_covers_path(kept, norm_path, opp_norms) for kept in kept_norms):
        return
    kept_paths.append(path)
    kept_norms.append(norm_path)


def _dedupe_search_roots(raw_paths, excluded_norms=(), opp_norms=frozenset()):
    kept_paths = []
    kept_norms = []
    for raw_path in raw_paths:
        for candidate in _split_raw_candidate(raw_path):
            _add_candidate_root(
                candidate, kept_paths, kept_norms, excluded_norms, opp_norms
            )
    return kept_paths


def _merge_found_files(collected_files, seen_files, files, remaining, matched):
    for file_path in files:
        _append_unique(collected_files, seen_files, file_path)
    return [name for name in remaining if name not in matched]


def _collect_from_search_roots(
    collect_path_list, kernel_names, excluded_norms, opp_norms
):
    collected_files = []
    seen_files = set()
    remaining = list(kernel_names)
    scan_excluded = list(excluded_norms)
    for path in collect_path_list:
        files, matched = _scan_kernel_files_with_matches(
            path, remaining, scan_excluded, opp_norms
        )
        remaining = _merge_found_files(
            collected_files, seen_files, files, remaining, matched
        )
        if not remaining:
            break
        norm_path = _normalize_path(path)
        if norm_path not in opp_norms:
            scan_excluded.append(norm_path)
    return collected_files, remaining


def _resolve_fault_kernel_names(output_root_path):
    if get_fault_kernel_name is _DEFAULT_GET_FAULT_KERNEL_NAME:
        return get_fault_kernel_names(output_root_path)
    kernel_name = get_fault_kernel_name(output_root_path)
    if isinstance(kernel_name, str) and kernel_name:
        return [kernel_name]
    return []


def collect_ops_files_env_var(output_root_path, ops_target_dir):
    kernel_names = _resolve_fault_kernel_names(output_root_path)
    if not kernel_names:
        log_info(
            "No fault operator file to collect, this is normal when no fault occurred."
        )
        return True

    env_var = EnvVarName()
    opp_roots = _resolve_opp_roots(env_var)
    opp_norms = frozenset(map(_normalize_path, opp_roots))
    excluded_norms = _build_excluded_paths(output_root_path, ops_target_dir)
    # Priority: NPU_COLLECT_PATH > ASCEND_CACHE_PATH > ASCEND_WORK_PATH >
    # $HOME/atc_data > ASCEND_CUSTOM_OPP_PATH > ASCEND_OPP_PATH > ./
    raw_paths = [
        ParamDict().get_arg("task_dir"),
        env_var.npu_collect_path,
        env_var.cache_path,
        env_var.work_path,
        os.path.join(env_var.home_path, "atc_data"),
        *env_var.custom_opp_paths,
        *opp_roots,
        env_var.current_path,
    ]
    collect_path_list = _dedupe_search_roots(raw_paths, excluded_norms, opp_norms)
    collect_files, missing_kernels = _collect_from_search_roots(
        collect_path_list, kernel_names, excluded_norms, opp_norms
    )
    if missing_kernels:
        log_warning(
            "The operator file of the fault kernel_name {} is not found.".format(
                ", ".join(missing_kernels)
            )
        )
    if collect_files:
        return collect_op_files(collect_files, ops_target_dir, COPY_MODE)
    return False


def check_launch_ops():
    if (ParamDict().get_command() == consts.launch_cmd) and (
        not ParamDict().get_ini("ops") == "1"
    ):
        log_debug("ops is not set on, skip collecting ops files.")
        return False
    return True


def collect_debug_kernel(output_root_path):
    ops_target_dir = os.path.join(output_root_path, "dfx", "ops")
    opp_path = EnvVarName().opp_path
    if opp_path is None:
        log_debug("ASCEND_OPP_PATH not set")
        return
    debug_kernel_path = os.path.join(opp_path, "debug_kernel")
    if (
        debug_kernel_path
        and f.check_access(debug_kernel_path)
        and f.check_dir(debug_kernel_path)
    ):
        if f.list_dir(debug_kernel_path):
            debug_kernel_target_path = os.path.join(
                ops_target_dir, os.path.basename(debug_kernel_path)
            )
            if debug_kernel_target_path.startswith(debug_kernel_path):
                log_debug("Cannot copy debug_kernel to %s" % debug_kernel_target_path)
            else:
                f.copy_dir(debug_kernel_path, debug_kernel_target_path)


def collect_file(output_root_path):
    ops_target_dir = os.path.join(output_root_path, "dfx", "ops")
    ret = False
    if ParamDict().get_command() == consts.launch_cmd:
        ops_source_dir = os.path.join(
            ParamDict().asys_output_timestamp_dir,
            "npu_collect_intermediates",
            "extra-info",
            "ops",
        )
        if f.check_dir(ops_source_dir):
            ret = f.collect_dir(ops_source_dir, ops_target_dir, MOVE_MODE)
        else:
            # The replayed task generated no operator files (e.g. no AI Core
            # involved). Keep the same normal-empty-state wording as the
            # collect path instead of reporting a collect failure.
            log_info(
                "No fault operator file to collect, this is normal when no fault occurred."
            )
            ret = True
    # SK场景下只生成host.o，没有device .o/.json，按算子名搜索必然失败，跳过兜底搜索
    elif is_sk_scenario(output_root_path):
        log_info(
            "SuperKernel scenario detected, skip searching operator files by kernel name."
        )
        ret = True
    else:
        ret = collect_ops_files_env_var(output_root_path, ops_target_dir)
    if not ret:
        log_warning(f"Failed to collect ops files to {ops_target_dir}.")


def collect_cfg_json(output_root_path, cfg_dir, json_dir, config):
    if not os.path.exists(json_dir):
        return False

    ret = True
    for path, _, files in os.walk(json_dir):
        if "/config/" not in path:
            continue
        for file in files:
            if not file.endswith(".json"):
                continue
            dst_dir = os.path.join(
                output_root_path,
                "dfx",
                "ops",
                config,
                cfg_dir,
                os.path.relpath(path, json_dir),
            )
            os.makedirs(dst_dir, exist_ok=True)
            file_ret = f.copy_file_to_dir(os.path.join(path, file), dst_dir)
            ret = ret and file_ret
    return ret


def collect_opp_config(output_root_path):
    opp_path = EnvVarName().opp_path
    if opp_path is None:
        log_debug("ASCEND_OPP_PATH is not set.")
        return False

    config_path = os.path.join(opp_path, "vendors", "config.ini")
    if not os.path.isfile(config_path):
        log_debug(f"The {config_path} is not a file.")
        return False
    try:
        with open(config_path, "r", encoding="utf-8") as cfg:
            cfg_content = cfg.read()
    except PermissionError:
        log_warning(f"The {config_path} file does not have the read permission.")
        return False

    load_priority = re.search("load_priority=(.+?)(?:\n|$)", cfg_content)
    if not load_priority:
        log_warning(f"The {config_path} file does not contain the load_priority field.")
        return False
    load_priority = load_priority.group(1).split(",")
    ret = True
    for cfg_dir in load_priority:
        # remove front and back spaces
        _cfg_dir = cfg_dir.strip()
        json_dir = os.path.join(opp_path, "vendors", _cfg_dir)
        vendor_ret = collect_cfg_json(
            output_root_path, _cfg_dir, json_dir, "vendor_config"
        )
        ret = ret and vendor_ret

    manifest_ret = f.copy_file_to_dir(
        config_path, os.path.join(output_root_path, "dfx", "ops", "vendor_config")
    )
    ret = ret and manifest_ret
    return ret


def collect_custom_opp_config(output_root_path):
    """Collect the config JSON files of every configured custom operator package.

    Returns ``True`` unless every configured package failed (a missing
    package directory or a copy error is logged per package).  A package
    that ships no ``/config/`` subtree contributes no files and is not an
    error; when no config file was copied, a warning is logged so the
    empty result is never silent.
    """
    custom_opp_paths = EnvVarName().custom_opp_paths
    if not custom_opp_paths:
        log_debug("ASCEND_CUSTOM_OPP_PATH is not set or has no valid path.")
        return False
    if len(custom_opp_paths) > 1:
        # Several packages may ship identically named config files, so each
        # tree is stored under its search-order index.  Record the mapping so
        # an index can be traced back to the package it came from.
        log_info(
            "ASCEND_CUSTOM_OPP_PATH search order: "
            + json.dumps(
                {str(index): path for index, path in enumerate(custom_opp_paths)}
            )
        )
    collected = False
    for index, custom_opp_path in enumerate(custom_opp_paths):
        # Keep the single-package layout unchanged.
        cfg_dir = "" if len(custom_opp_paths) == 1 else str(index)
        if collect_cfg_json(
            output_root_path, cfg_dir, custom_opp_path, "custom_config"
        ):
            collected = True
        else:
            log_warning(
                f"Failed to collect custom operator config from {custom_opp_path}."
            )
    # A package without a /config/ subtree copies no file yet is not an
    # error; only an output without any file means nothing was collected.
    # Count files, not directory entries: collect_cfg_json creates the
    # per-package directories before copying, so failed copies still
    # leave empty directories behind.
    custom_config_root = os.path.join(output_root_path, "dfx", "ops", "custom_config")
    if not any(files for _, _, files in os.walk(custom_config_root)):
        log_warning(
            "No custom operator config was collected from ASCEND_CUSTOM_OPP_PATH."
        )
    return collected


def collect_ops(output_root_path):
    if not check_launch_ops():
        return

    if not collect_ops_from_dump(output_root_path):
        collect_file(output_root_path)
    collect_debug_kernel(output_root_path)
    collect_opp_config(output_root_path)
    collect_custom_opp_config(output_root_path)
