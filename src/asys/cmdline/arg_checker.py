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
import enum
import re
from common.const import RetCode
from common import log_error
from common import FileOperate as f
from common import DeviceInfo
from common.const import DEVICE_ID_MIN, DEVICE_ID_MAX


__all__ = [
    "ArgChecker",
    "check_arg_exist_dir",
    "check_arg_executable",
    "check_arg_create_dir",
]


def empty_str_check(arg_name, arg_val):
    if arg_val == "":
        log_error(
            'Argument "{0}" can not be empty string, argument value: "{1}"'.format(
                arg_name, arg_val
            )
        )
        return RetCode.ARG_EMPTY_STRING
    return RetCode.SUCCESS


def space_check(arg_name, arg_val):
    if " " in arg_val:
        log_error(
            'Argument "{0}" can not have space character, argument value: "{1}"'.format(
                arg_name, arg_val
            )
        )
        return RetCode.ARG_SAPCE_STRING
    return RetCode.SUCCESS


def ill_char_check(arg_name, arg_val):
    pattern = r"^[a-zA-Z0-9_\-/\.]+"
    rex = bool(re.fullmatch(pattern, arg_val))
    if not rex:
        log_error(
            f"Argument {arg_name} is invalid, only characters in [a-zA-Z0-9_./-], input {arg_val}"
        )
        return RetCode.ARG_ILLEGAL_STRING
    return RetCode.SUCCESS


def path_str_check(arg_name, arg_val):
    if empty_str_check(arg_name, arg_val) != RetCode.SUCCESS:
        return RetCode.ARG_EMPTY_STRING
    if space_check(arg_name, arg_val) != RetCode.SUCCESS:
        return RetCode.ARG_SAPCE_STRING
    if ill_char_check(arg_name, arg_val) != RetCode.SUCCESS:
        return RetCode.ARG_ILLEGAL_STRING
    return RetCode.SUCCESS


def check_arg_exist_dir(arg_name, arg_val):
    """
    Check if arg_val is an exist dir.

    Args:
        arg_val: The value of arg to check

    Returns:
        RetCode: return code (SUCCESS:0, FAILED:1)
    """
    ret = path_str_check(arg_name, arg_val)
    if ret != RetCode.SUCCESS:
        return ret
    if not os.path.isdir(arg_val):
        log_error(
            'Argument "{0}" is not an existing directory, argument value: "{1}"'.format(
                arg_name, arg_val
            )
        )
        return RetCode.ARG_NO_EXIST_DIR
    return RetCode.SUCCESS


def check_arg_executable(arg_name, arg_val):
    """
    Check if arg_val is an executable command.

    Args:
        arg_val: The value of arg to check

    Returns:
        RetCode: return code (SUCCESS:0, FAILED:1)
    """
    if empty_str_check(arg_name, arg_val.strip()) != RetCode.SUCCESS:
        return RetCode.ARG_EMPTY_STRING

    check_exe = re.compile(r"sh|.*/sh|bash|.*/bash|python[0-9.]*|.*/python[0-9.]*")
    if (
        check_exe.match(arg_val.strip())
        and check_exe.match(arg_val.strip()).group() == arg_val.strip()
    ):
        log_error(
            f'Argument "{arg_name}" has no executable script, argument value: "{arg_val}"'
        )
        return RetCode.ARG_NO_EXECUTABLE

    check_exe = re.compile(
        r"sh |.*/sh |bash |.*/bash |python[0-9.]* |.*/python[0-9.]* "
    )
    if not check_exe.match(arg_val.lstrip()):
        return RetCode.SUCCESS

    check_script = re.compile(
        r"sh .*?\.sh|.*?/sh .*?\.sh|bash .*?\.sh|.*?/bash .*?\.sh|"
        r"sh .*?\.bash|.*?/sh .*?\.bash|bash .*?\.bash|.*?/bash .*?\.bash|"
        r"python[0-9.]*? .*?\.py|.*?/python[0-9.]*? .*?\.py"
    )
    if not check_script.match(arg_val.strip()):
        log_error(
            f'Argument "{arg_name}" has no executable script, argument value: "{arg_val}"'
        )
        return RetCode.ARG_NO_EXECUTABLE
    return RetCode.SUCCESS


def check_arg_create_dir(arg_name, arg_val):
    """
    Check if arg_value is a directory string.
    If arg_val is not exist, it will find its parent dir and check.

    Args:
        arg_val: The value of arg to check

    Returns:
        RetCode: return code (SUCCESS:0, FAILED:1)
    """

    def create_dir_reverse_scan(scan_path):
        while True:
            if os.access(scan_path, os.F_OK):
                if os.access(scan_path, os.W_OK):
                    if f.create_dir(arg_val):
                        return RetCode.SUCCESS
                    if os.path.isdir(arg_val) and os.access(arg_val, os.W_OK):
                        return RetCode.SUCCESS
                    return RetCode.ARG_CREATE_DIR_FAILED
                else:
                    return RetCode.ARG_CREATE_DIR_FAILED
            if scan_path == "/":
                break
            scan_path = os.path.dirname(scan_path)
        return RetCode.ARG_CREATE_DIR_FAILED

    ret = path_str_check(arg_name, arg_val)
    if ret != RetCode.SUCCESS:
        return ret

    arg_val = os.path.abspath(arg_val)
    if os.path.exists(arg_val):
        if not os.path.isdir(arg_val):
            log_error(
                'Argument "{0}" exists but is not a directory, argument value: "{1}"'.format(
                    arg_name, arg_val
                )
            )
            return RetCode.ARG_NO_EXIST_DIR
        if not os.access(arg_val, os.W_OK):
            log_error(
                'Argument "{0}" is not permissible to write, argument value: "{1}"'.format(
                    arg_name, arg_val
                )
            )
            return RetCode.ARG_NO_WRITABLE_PERMISSION
        return RetCode.SUCCESS
    else:
        scan_path = os.path.dirname(arg_val)
        ret = create_dir_reverse_scan(scan_path)
        if ret != RetCode.SUCCESS:
            log_error(
                'Argument "{0}" is not permissible to create, argument value: "{1}"'.format(
                    arg_name, arg_val
                )
            )
        return ret


def check_arg_tar(arg_name, arg_val):
    if arg_val.upper() not in ["F", "T", "FALSE", "TRUE"]:
        log_error(
            'Argument "{0}" should be in ["F", "T", "False", "True"], input: "{1}"'.format(
                arg_name, arg_val
            )
        )
        return RetCode.FAILED
    return RetCode.SUCCESS


def check_arg_device_id(arg_name, arg_val):
    if arg_val < DEVICE_ID_MIN or arg_val > DEVICE_ID_MAX:
        log_error(
            'Argument "{}" value should be in range [{}, {}], input: "{}"'.format(
                arg_name, DEVICE_ID_MIN, DEVICE_ID_MAX, arg_val
            )
        )
        return RetCode.FAILED
    # The device count needs a DSMI handle, whose flavor is selected by the
    # environment type. Probe the type first so a failed detection fails with
    # its own reason instead of loading a wrong library and reporting the
    # misleading "'-d' value should be in [0, 0)" error. The import stays
    # local: a module-level one would cycle params -> common -> interface
    # -> params. Going through ParamDict also honors the env type already
    # set by the callers (tests set it explicitly) instead of probing again.
    from params import ParamDict

    if ParamDict().get_env_type() == RetCode.FAILED:
        log_error("Failed to obtain the execution environment type.")
        return RetCode.FAILED
    devices_num = DeviceInfo().get_device_count()
    if arg_val >= devices_num:
        log_error(
            "'-d' value should be in [0, {}), input {}".format(devices_num, arg_val)
        )
        return RetCode.FAILED
    return RetCode.SUCCESS


def check_arg_exist_or_read_permissibale(arg_name, arg_val):
    """
       Check if arg_value is a directory string.
       If arg_val is not exist,
       If arg_val is not read permissibale

    Args:
        arg_val: The value of arg to check

    Returns:
        RetCode: return code (SUCCESS:0, FAILED:1)
    """

    ret = path_str_check(arg_name, arg_val)
    if ret != RetCode.SUCCESS:
        return ret
    arg_val = os.path.abspath(arg_val)
    if f.check_exists(arg_val):
        if not f.check_access(arg_val, os.R_OK):
            log_error(
                'Argument "{0}" is not permissible to read, argument value: "{1}"'.format(
                    arg_name, arg_val
                )
            )
            return RetCode.ARG_NO_WRITABLE_PERMISSION
        if arg_name == "file" and not f.check_file(arg_val):
            log_error(f"{arg_val} is not a file.")
            return RetCode.FAILED
        if arg_name == "path" and f.check_empty(arg_val):
            log_error(f"{arg_val} is not a directory or is empty.")
            return RetCode.FAILED
        return RetCode.SUCCESS
    else:
        log_error(f"{arg_val}: no such file or directory.")
        return RetCode.FAILED


def check_core_file(_arg_name, arg_val):
    if not (f.check_exists(arg_val) and f.check_file(arg_val)):
        log_error(f"{arg_val} is not a file or does not exist.")
        return RetCode.FAILED
    return RetCode.SUCCESS


def check_symbol_path(arg_name, arg_val):
    arg_list = [path.strip() for path in arg_val.split(",") if path.strip()]
    for dir_path in arg_list:
        if f.check_valid_dir(dir_path):
            return RetCode.SUCCESS
    log_error(
        f"Argument {arg_name} is invalid, no readable directory found in {arg_val}, "
        "please check whether it is a directory and readable."
    )
    return RetCode.FAILED


class ArgChecker(enum.Enum):
    """The arg type for check."""

    DIR_EXIST = check_arg_exist_dir
    DIR_CREATE = check_arg_create_dir
    EXECUTABLE = check_arg_executable
    TAR_CHECK = check_arg_tar
    DEVICE_ID = check_arg_device_id
    FILE_PATH_EXIST_R = check_arg_exist_or_read_permissibale
    CORE_FILE = check_core_file
    SYMBOL_PATH = check_symbol_path
