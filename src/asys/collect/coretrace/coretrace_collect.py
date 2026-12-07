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

import errno
import os
import re
import subprocess
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from common import FileOperate as f
from common import log_error, log_warning
from common.cmd_run import check_command, run_timed
from common.const import ADDR2LINE_TIMEOUT
from common.task_common import out_progress_bar

_ADDR_PREFIX_RE = re.compile(r"^0[xX]([0-9a-fA-F]+):")


class _DirtyFlag:
    __slots__ = ("dirty",)

    def __init__(self, dirty=True):
        self.dirty = dirty


class _TrackedMappingList(list):
    def __init__(self, flag, iterable=()):
        super().__init__(iterable)
        self._flag = flag

    def append(self, item):
        super().append(item)
        self._flag.dirty = True

    def extend(self, iterable):
        super().extend(iterable)
        self._flag.dirty = True

    def insert(self, index, item):
        super().insert(index, item)
        self._flag.dirty = True

    def pop(self, index=-1):
        item = super().pop(index)
        self._flag.dirty = True
        return item

    def remove(self, value):
        super().remove(value)
        self._flag.dirty = True

    def clear(self):
        if self:
            super().clear()
            self._flag.dirty = True

    def reverse(self):
        super().reverse()
        self._flag.dirty = True

    def sort(self, *, key=None, reverse=False):
        super().sort(key=key, reverse=reverse)
        self._flag.dirty = True

    def __setitem__(self, index, value):
        super().__setitem__(index, value)
        self._flag.dirty = True

    def __delitem__(self, index):
        super().__delitem__(index)
        self._flag.dirty = True

    def __iadd__(self, other):
        result = super().__iadd__(other)
        self._flag.dirty = True
        return result

    def __imul__(self, value):
        result = super().__imul__(value)
        self._flag.dirty = True
        return result


class _TrackedMappingDict(dict):
    def __init__(self, flag, initial=None):
        super().__init__()
        self._flag = flag
        if initial is not None:
            self.update(initial)

    def _wrap_value(self, value):
        if isinstance(value, _TrackedMappingList):
            if value._flag is self._flag:
                return value
            return _TrackedMappingList(self._flag, value)
        if isinstance(value, list):
            return _TrackedMappingList(self._flag, value)
        return value

    def __setitem__(self, key, value):
        super().__setitem__(key, self._wrap_value(value))
        self._flag.dirty = True

    def __delitem__(self, key):
        super().__delitem__(key)
        self._flag.dirty = True

    def pop(self, *args):
        prev_len = len(self)
        result = super().pop(*args)
        if len(self) != prev_len:
            self._flag.dirty = True
        return result

    def popitem(self):
        item = super().popitem()
        self._flag.dirty = True
        return item

    def clear(self):
        if self:
            super().clear()
            self._flag.dirty = True

    def setdefault(self, key, default=None):
        if key in self:
            return self[key]
        wrapped = self._wrap_value(default)
        super().__setitem__(key, wrapped)
        self._flag.dirty = True
        return wrapped

    def update(self, *args, **kwargs):
        if len(args) > 1:
            raise TypeError(f"update expected at most 1 arguments, got {len(args)}")
        changed = False
        try:
            if args:
                other = args[0]
                keys_method = getattr(other, "keys", None)
                if keys_method is not None:
                    for key in keys_method():
                        super().__setitem__(key, self._wrap_value(other[key]))
                        changed = True
                else:
                    for key, value in other:
                        super().__setitem__(key, self._wrap_value(value))
                        changed = True
            for key, value in kwargs.items():
                super().__setitem__(key, self._wrap_value(value))
                changed = True
        finally:
            if changed:
                self._flag.dirty = True

    def __ior__(self, other):
        self.update(other)
        return self


class ParseData:
    def __init__(self):
        self._dirty_flag = _DirtyFlag(True)
        self._maps = _TrackedMappingDict(self._dirty_flag)
        self.sig = 0
        self.pid = -1
        self.tgid = -1
        self.comm = ""
        self._starts = []
        self._intervals = []
        self._has_overlap = False
        self._prefix_max_end = []

    @property
    def maps(self):
        return self._maps

    @maps.setter
    def maps(self, value):
        if value is self._maps:
            self._dirty_flag.dirty = True
            return
        flag = _DirtyFlag(True)
        self._maps = _TrackedMappingDict(flag, value)
        self._dirty_flag = flag

    def add_mapping(self, bin_name, start_addr, end_addr):
        mappings = dict.get(self._maps, bin_name)
        if mappings is None:
            mappings = _TrackedMappingList(self._dirty_flag)
            dict.__setitem__(self._maps, bin_name, mappings)
        mappings.append((start_addr, end_addr))
        self._dirty_flag.dirty = True

    def _rebuild_index(self):
        intervals = []
        order = 0
        for bin_name, mappings in self._maps.items():
            if not bin_name or not mappings:
                continue
            base_addr = min(start_addr for start_addr, _ in mappings)
            for start_addr, end_addr in mappings:
                if start_addr < end_addr:
                    intervals.append((start_addr, end_addr, bin_name, base_addr, order))
                order += 1
        intervals.sort(key=lambda item: (item[0], item[4]))
        self._intervals = intervals
        self._starts = [item[0] for item in intervals]
        has_overlap = False
        prefix_max_end = []
        max_end = -1
        for idx, item in enumerate(intervals):
            if idx > 0 and item[0] < max_end:
                has_overlap = True
            max_end = max(max_end, item[1])
            prefix_max_end.append(max_end)
        self._has_overlap = has_overlap
        self._prefix_max_end = prefix_max_end if has_overlap else []
        self._dirty_flag.dirty = False

    def lookup(self, lookup_addr):
        if self._dirty_flag.dirty:
            self._rebuild_index()
        if not self._starts:
            return None
        idx = bisect_right(self._starts, lookup_addr) - 1
        if idx < 0:
            return None
        if not self._has_overlap:
            start_addr, end_addr, bin_name, base_addr, _ = self._intervals[idx]
            if start_addr <= lookup_addr < end_addr:
                return bin_name, base_addr
            return None
        best = None
        best_order = None
        intervals = self._intervals
        prefix_max_end = self._prefix_max_end
        while idx >= 0 and prefix_max_end[idx] > lookup_addr:
            start_addr, end_addr, bin_name, base_addr, order = intervals[idx]
            if start_addr <= lookup_addr < end_addr and (
                best_order is None or order < best_order
            ):
                best = (bin_name, base_addr)
                best_order = order
            idx -= 1
        return best


class ParseCoreTrace:
    # Kept on the class so tests constructing instances via object.__new__
    # (without __init__) still have a lock; only guards brief in-memory updates.
    lock = Lock()
    PARSE_FILE_WORKERS = 8
    ADDR2LINE_BATCH_SIZE = 128

    def __init__(self, symbol, file=None):
        self.file = file
        self.symbol_path = symbol
        self.__addr2line = "addr2line"
        self.warned = False
        # Keep the already-warned binaries per instance, otherwise the warning
        # is suppressed for every later analysis in the same process.
        self.missing_binary = set()
        self._binary_path_cache = {}
        self._symbol_cache = {}
        self._binary_locks = {}

    def check_tool_exists(self):
        if not check_command(self.__addr2line):
            log_error("The addr2line tool does not exist, install it before using it.")
            return False
        return True

    def warn_missing(self, binary_path):
        with self.lock:
            if binary_path not in self.missing_binary:
                log_warning(f"{os.path.realpath(binary_path)} is not exists.")
                self.missing_binary.add(binary_path)

    def _resolve_binary_path(self, bin_name_path):
        with self.lock:
            cached = self._binary_path_cache.get(bin_name_path)
        if cached is not None:
            return cached

        bin_name_str = bin_name_path.split("/")[-1]
        resolved_path = bin_name_path
        exists = False
        if self.symbol_path:
            for path in self.symbol_path:
                binary_path = os.path.join(path, bin_name_str)
                if os.path.exists(binary_path):
                    resolved_path = binary_path
                    exists = True
                    break
                self.warn_missing(binary_path)
            else:
                exists = os.path.exists(bin_name_path)
        else:
            exists = os.path.exists(bin_name_path)
            if not exists:
                self.warn_missing(bin_name_path)

        result = (resolved_path, exists)
        with self.lock:
            self._binary_path_cache.setdefault(bin_name_path, result)
        return result

    def get_binary_path(self, bin_name_path):
        return self._resolve_binary_path(bin_name_path)[0]

    @staticmethod
    def run_addr2line(cmd):
        # Only stdout is kept, so a PIPE on stderr would fill up and block
        # addr2line once it has more than a pipe buffer of diagnostics, leaving
        # both sides waiting. STDOUT is not an option either: it would mix the
        # diagnostics into the parsed -Cifps result, so drop them instead.
        # #399 超时规格：addr2line 逐帧符号化超时 1 分钟。经 run_timed 的
        # communicate(timeout) 等待：超时 kill 整个进程组（孙进程无残留），
        # 部分输出被丢弃、按"该帧无符号"降级返回空列表，解析线程不永久阻塞
        # （检视意见：自建 Timer + readlines 在 D 状态下无法解除阻塞，且
        # kill 生效时会把部分行当成功结果返回）。
        try:
            ret = run_timed(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                timeout=ADDR2LINE_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return []
        # run_timed 带编码返回 str，逐行列表保持 readlines 语义
        return ret.stdout.splitlines(keepends=True)

    @staticmethod
    def _parse_batch_output(deltas, out):
        """Split batched `addr2line -Cifps -a` lines back into per-delta tuples."""
        if not out:
            return None
        expected = [int(delta, 16) for delta in deltas]
        grouped = [[] for _ in deltas]
        current_idx = -1
        for line in out:
            match = _ADDR_PREFIX_RE.match(line)
            if match:
                addr_val = int(match.group(1), 16)
                next_idx = current_idx + 1
                if next_idx >= len(expected) or addr_val != expected[next_idx]:
                    return None
                current_idx = next_idx
                grouped[current_idx].append(line)
            else:
                if current_idx < 0:
                    return None
                grouped[current_idx].append(line)
        if current_idx != len(expected) - 1:
            return None
        return {delta: tuple(lines) for delta, lines in zip(deltas, grouped)}

    @staticmethod
    def _format_frame_lines(fp, delta, bin_name, out):
        if not out:
            return f"0x{fp:x}    {delta}    {bin_name}\n"
        stripped_bin = bin_name.strip()
        return "".join(
            f"0x{fp:x}    {func.strip()}    {stripped_bin}\n" for func in out
        )

    def _invoke_addr2line(self, cmd):
        try:
            return self.run_addr2line(cmd), False
        except (OSError, ValueError) as e:
            with self.lock:
                if not self.warned:
                    log_warning(f'Run "{" ".join(cmd)}" failed, error detail: {e}')
                    self.warned = True
            return [], True

    def _resolve_single_delta(self, bin_path, delta):
        cmd = [self.__addr2line, "-Cifps", "-e", bin_path, "-a", delta]
        out, failed = self._invoke_addr2line(cmd)
        return tuple(out), failed

    def _resolve_binary_chunk(self, bin_path, bin_exists, chunk):
        if len(chunk) == 1:
            delta = chunk[0]
            lines, _ = self._resolve_single_delta(bin_path, delta)
            return {delta: lines}, False

        cmd = [self.__addr2line, "-Cifps", "-e", bin_path, "-a", *chunk]
        try:
            out = self.run_addr2line(cmd)
            batch_error = None
        except (OSError, ValueError) as e:
            out = []
            batch_error = e

        if batch_error is None:
            parsed = self._parse_batch_output(chunk, out)
            if parsed is not None:
                return parsed, False

        resolved = {}
        first_delta = chunk[0]
        first_lines, first_failed = self._resolve_single_delta(bin_path, first_delta)
        resolved[first_delta] = first_lines

        is_e2big = getattr(batch_error, "errno", None) == errno.E2BIG
        if (isinstance(batch_error, OSError) and not is_e2big and first_failed) or (
            batch_error is None and not out and not bin_exists and not first_lines
        ):
            for delta in chunk[1:]:
                resolved[delta] = ()
            return resolved, True

        for delta in chunk[1:]:
            lines, _ = self._resolve_single_delta(bin_path, delta)
            resolved[delta] = lines
        return resolved, False

    def _resolve_pending_symbols(self, pending_by_binary, progress_cb=None):
        resolved = {}
        for (bin_path, bin_exists), deltas in pending_by_binary.items():
            with self.lock:
                bin_lock = self._binary_locks.setdefault(bin_path, Lock())
            with bin_lock:
                uncached = []
                cached_count = 0
                with self.lock:
                    for delta in deltas:
                        cached = self._symbol_cache.get((bin_path, delta))
                        if cached is not None:
                            resolved[(bin_path, delta)] = cached
                            cached_count += 1
                        else:
                            uncached.append(delta)
                if progress_cb is not None and cached_count:
                    progress_cb(cached_count)
                if not uncached:
                    continue

                batch_size = max(1, self.ADDR2LINE_BATCH_SIZE)
                binary_results = {}
                for offset in range(0, len(uncached), batch_size):
                    end = offset + batch_size
                    chunk = uncached[offset:end]
                    chunk_results, stop_binary = self._resolve_binary_chunk(
                        bin_path, bin_exists, chunk
                    )
                    binary_results.update(chunk_results)
                    if stop_binary:
                        skipped = uncached[end:]
                        for remaining_delta in skipped:
                            binary_results[remaining_delta] = ()
                        if progress_cb is not None:
                            progress_cb(len(chunk) + len(skipped))
                        break
                    if progress_cb is not None:
                        progress_cb(len(chunk))

                with self.lock:
                    for delta, lines in binary_results.items():
                        self._symbol_cache[(bin_path, delta)] = lines
                        resolved[(bin_path, delta)] = lines
        return resolved

    def _prepare_frame(self, fp, data, shift):
        lookup_addr = fp - shift
        match = data.lookup(lookup_addr)
        if match is None:
            return ""
        bin_name, base_addr = match
        bin_path, bin_exists = self._resolve_binary_path(bin_name)
        delta = hex(lookup_addr - base_addr)
        return (fp, bin_name, bin_path, bin_exists, delta)

    def parse_addr_src_line(self, fp, data, shift):
        lookup_addr = fp - shift
        match = data.lookup(lookup_addr)
        if match is None:
            return ""
        bin_name, base_addr = match
        bin_path, _ = self._resolve_binary_path(bin_name)
        delta = hex(lookup_addr - base_addr)
        cache_key = (bin_path, delta)
        with self.lock:
            out = self._symbol_cache.get(cache_key)
        if out is None:
            out, _ = self._resolve_single_delta(bin_path, delta)
            with self.lock:
                self._symbol_cache[cache_key] = out
        return self._format_frame_lines(fp, delta, bin_name, out)

    def _parse_line_entry(self, line, parse_data, defer_symbolize=False):
        line_parts = line.split()
        this_line = line.strip() + "\n"
        try:
            if line_parts[0] == "Signal":
                parse_data.sig = int(line_parts[1])
                return this_line
            if line_parts[0] == "PID":
                parse_data.pid = int(line_parts[1])
                parse_data.tgid = int(line_parts[3])
                parse_data.comm = line_parts[5]
                return "\n" + this_line
            if line_parts[0].startswith("#"):
                shift = 0 if line_parts[0] == "#0" else 4
                fp = int(line_parts[1].strip("\x00"), base=16)
                if defer_symbolize:
                    return self._prepare_frame(fp, parse_data, shift)
                return self.parse_addr_src_line(fp, parse_data, shift)
            if line_parts[0] == "[<0>]" or "(deleted)" in line:
                return this_line
            if "uburma" in line or "davinci_manager" in line:
                return ""
            start_addr, end_addr = (
                int(addr, base=16) for addr in line_parts[0].split("-")
            )
            bin_name = line_parts[1].strip("\x00")
            parse_data.add_mapping(bin_name, start_addr, end_addr)
            return ""
        except (IndexError, ValueError):
            return this_line

    def parse_line(self, line, parse_data):
        return self._parse_line_entry(line, parse_data, defer_symbolize=False)

    def parse_file(self, file_lines, count):
        if self.file:
            count = len(file_lines)
        parse_data = ParseData()
        entries = []
        pending_by_binary = {}
        for index, line in enumerate(file_lines):
            if self.file:
                out_progress_bar(count * 2, index)
            entry = self._parse_line_entry(line, parse_data, defer_symbolize=True)
            if not entry:
                continue
            entries.append(entry)
            if isinstance(entry, tuple):
                _, _, bin_path, bin_exists, delta = entry
                pending_by_binary.setdefault((bin_path, bin_exists), {})[delta] = None

        if pending_by_binary:
            progress_cb = None
            if self.file:
                total_symbols = sum(
                    len(deltas) for deltas in pending_by_binary.values()
                )
                resolved_symbols = 0

                def _report_symbol_progress(done_count):
                    nonlocal resolved_symbols
                    resolved_symbols += done_count
                    out_progress_bar(
                        total_symbols * 2, total_symbols + resolved_symbols
                    )

                progress_cb = _report_symbol_progress
            resolved = self._resolve_pending_symbols(
                pending_by_binary, progress_cb=progress_cb
            )
        else:
            if self.file:
                out_progress_bar(count, count)
            resolved = {}
        output_chunks = []
        for entry in entries:
            if isinstance(entry, tuple):
                fp, bin_name, bin_path, _, delta = entry
                out = resolved.get((bin_path, delta), ())
                output_chunks.append(self._format_frame_lines(fp, delta, bin_name, out))
            else:
                output_chunks.append(entry)
        return "".join(output_chunks)

    def start_parse_file(self, coretrace_file, count=0):
        """Parsing a single file"""
        coretrace_file_name = coretrace_file.split(os.sep)[-1]
        if not coretrace_file_name.startswith("coretrace"):
            log_error(f"The {coretrace_file} file is not in coretrace format.")
            return False
        # Check whether the addr2line tools exist.
        if not self.check_tool_exists():
            return False
        with open(coretrace_file, "r", encoding="utf-8", errors="replace") as fp:
            file_lines = fp.readlines()
        if not file_lines:
            log_error(f"The {coretrace_file_name} file is empty.")
            return False

        try:
            parsed_lines = self.parse_file(file_lines, count)
        except (ValueError, IndexError, TypeError) as e:
            log_error(f"Parse {coretrace_file} failed, error detail: {e}")
            return False

        with open(coretrace_file, "w", encoding="utf-8") as fw:
            fw.write(parsed_lines)
        return True

    def save_file_result(self, coretrace_file, count, num, results):
        ret = self.start_parse_file(coretrace_file, count)
        out_progress_bar(count, num)
        if not ret:
            log_error(f'Failed to analyze the "{coretrace_file}" file.')
        with self.lock:
            results.append(ret)

    def run(self, coretrace_path, count=0):
        coretrace_dirs = f.walk_dir(coretrace_path)
        if not coretrace_dirs or not self.check_tool_exists():
            return False
        num = 0
        results = []
        file_tasks = []
        for dirs, _, files in coretrace_dirs:
            for file in files:
                if not file.startswith("coretrace"):
                    # Same rule as start_parse_file: coretrace artefacts carry no
                    # .txt suffix (coretrace.log-daemon.<pid>.<n>.<ts>).
                    continue
                coretrace_file = os.path.join(dirs, file)
                num += 1
                file_tasks.append((coretrace_file, num))
        if file_tasks:
            max_workers = min(self.PARSE_FILE_WORKERS, len(file_tasks))
            with ThreadPoolExecutor(max_workers=max_workers) as file_pool:
                futures = [
                    file_pool.submit(
                        self.save_file_result, coretrace_file, count, file_num, results
                    )
                    for coretrace_file, file_num in file_tasks
                ]
                for (coretrace_file, _), future in zip(file_tasks, futures):
                    try:
                        future.result()
                    except Exception as e:  # noqa: BLE001
                        log_error(
                            f'Failed to analyze the "{coretrace_file}" file, error detail: {e}'
                        )
                        with self.lock:
                            results.append(False)
        out_progress_bar(count, count)
        return any(results)
