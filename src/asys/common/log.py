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

import logging
import threading


__all__ = [
    "log_debug",
    "log_info",
    "log_warning",
    "log_error",
    "log_lines",
    "close_log",
    "open_log",
]

LOG_FORMAT = "%(asctime)s [ASYS] [%(levelname)s]: %(message)s"
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
_LOG_LOCK = threading.RLock()

# One log record must not exceed 1024 bytes, prefix included.
MAX_LOG_BYTES = 1024
_LOG_PREFIX_MAX_BYTES = len("2026-12-31 23:59:59,999 [ASYS] [WARNING]: ")
MAX_LOG_MSG_BYTES = MAX_LOG_BYTES - _LOG_PREFIX_MAX_BYTES
# Upper bound of the records emitted for one piece of multi-line output.
MAX_LOG_LINES = 50
# Upper bound used when the full output could not be saved to a file.
MAX_LOG_LINES_UNSAVED = 500


def _log(log_func, log_str, force=False):
    with _LOG_LOCK:
        if not force:
            log_func(log_str)
            return

        disable_level = logging.getLogger().manager.disable
        logging.disable(logging.NOTSET)
        try:
            log_func(log_str)
        finally:
            logging.disable(disable_level)


def log_debug(log_str):
    _log(logging.debug, log_str)


def log_info(log_str, force=False):
    _log(logging.info, log_str, force)


def log_warning(log_str, force=False):
    _log(logging.warning, log_str, force)


def log_error(log_str):
    _log(logging.error, log_str)


def _truncate_bytes(text, max_bytes):
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text
    # "ignore" drops the leading bytes of a multi-byte character cut in half
    return encoded[: max_bytes - 3].decode("utf-8", errors="ignore") + "..."


def log_lines(log_func, text, hint="", max_lines=MAX_LOG_LINES):
    """Log multi-line output one record per line.

    A record must not contain line breaks or exceed MAX_LOG_BYTES, and the
    records emitted for one call must not grow with the output size, so every
    line is truncated and at most `max_lines` lines are logged. When lines
    are left out, a last record says how many, followed by `hint` (for
    example where the full output is saved). `max_lines` bounds the records
    of this call and may be raised when the full output could not be saved
    (for example the disk is full).
    """
    lines = [line for line in (text or "").splitlines() if line.strip()]
    for line in lines[:max_lines]:
        log_func(_truncate_bytes(line, MAX_LOG_MSG_BYTES))
    omitted = len(lines) - max_lines
    if omitted > 0:
        unit = "line" if omitted == 1 else "lines"
        verb = "is" if omitted == 1 else "are"
        notice = f"... {omitted} more {unit} {verb} omitted."
        # The hint (for example a long output path) is part of this record and
        # must be bounded as well.
        log_func(
            _truncate_bytes(f"{notice} {hint}" if hint else notice, MAX_LOG_MSG_BYTES)
        )


def open_log():
    with _LOG_LOCK:
        logging.disable(logging.NOTSET)


def close_log():
    with _LOG_LOCK:
        logging.disable(logging.INFO)
        logging.disable(logging.DEBUG)
        logging.disable(logging.WARNING)
