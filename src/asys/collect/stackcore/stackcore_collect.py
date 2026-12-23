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
import shlex
import subprocess
import stat
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from threading import Lock

from common import FileOperate as f
from common import log_error, log_warning, log_debug
from common.cmd_run import check_command, run_cmd_output
from common.task_common import out_progress_bar, str_to_hex, is_hexadecimal
from common.const import ADDR_LEN_HEX, ADDR2LINE_TIMEOUT

_ELF_TYPE_RE = re.compile(r"^[ \t]*Type:[ \t]+(EXEC|DYN|REL|CORE|NONE)\b", re.MULTILINE)
_ADDR_LINE_RE = re.compile(r"^0[xX][0-9a-fA-F]+$")
_STACK_FRAME_RE = re.compile(r"^#[0-9]+\S*\s+(\S+)\s+(\S+)\s+\S+")
_MULTI_SPACE_RE = re.compile(r" +")
_ADDR2LINE_ERRORS = (
    OSError,
    TypeError,
    AttributeError,
    subprocess.CalledProcessError,
    subprocess.TimeoutExpired,
    UnicodeDecodeError,
)


class ParseStackCore:
    PARSE_FILE_WORKERS = 8
    ADDR2LINE_BATCH_SIZE = 128
    MAX_SINGLE_TIMEOUTS = 2

    def __init__(self, symbol, file=None):
        self.file = file
        self.symbol_path = (
            (symbol,) if isinstance(symbol, str) and symbol else tuple(symbol or ())
        )
        self.__readelf = "readelf"
        self.__addr2line = "addr2line"
        self.output_logs = {}
        self.lock = Lock()
        self._binary_path_cache = {}
        self._binary_valid_cache = {}
        self._exec_cache = {}
        self._symbol_cache = {}
        self._binary_locks = {}

    def _cached_lookup(self, cache, key, candidates):
        with self.lock:
            if key in cache:
                return cache[key]
        path, cacheable = self._scan_binary_paths(candidates)
        if not cacheable:
            return path
        with self.lock:
            return cache.setdefault(key, path)

    def _get_binary_lock(self, binary_path):
        with self.lock:
            return self._binary_locks.setdefault(binary_path, Lock())

    def check_tool_exists(self):
        if not check_command(self.__readelf):
            log_error("The readelf tool does not exist. Install it before using it.")
            return False
        if not check_command(self.__addr2line):
            log_error("The addr2line tool does not exist. Install it before using it.")
            return False
        return True

    @staticmethod
    def write_res_file(file_name, file_lines):
        try:
            with open(file_name, "w", encoding="utf-8") as fw:
                fw.writelines(file_lines)
        except OSError as e:
            log_error(e)
            return False
        return True

    def error(self, msg):
        if self.file:
            log_error(msg)

    def warning(self, so_name, msg):
        if not self.file:
            return
        with self.lock:
            if self.output_logs.get(so_name) != msg:
                log_warning(msg)
                self.output_logs[so_name] = msg

    def _filter_addr2line_output(self, so_name, output):
        output_lines = output.decode(errors="replace").strip().split("\n")
        result_lines = []
        for line in output_lines:
            if line.startswith(f"{self.__addr2line}: "):
                warning_info = f"{so_name} {line.split(':')[-1]}"
                self.warning(so_name, warning_info)
                continue
            result_lines.append(line)
        return result_lines

    def _invoke_addr2line(self, so_name, addresses, with_addr=False):
        try:
            cmd = [self.__addr2line, "-e", so_name, "-f", "-C", "-s", "-i"]
            if with_addr:
                cmd.append("-a")
            cmd.extend(hex(addr) for addr in addresses)
            output = subprocess.check_output(
                cmd, stderr=subprocess.STDOUT, timeout=ADDR2LINE_TIMEOUT
            )
            return self._filter_addr2line_output(so_name, output), None
        except _ADDR2LINE_ERRORS as e:
            return None, e

    @staticmethod
    def _valid_symbols(lines):
        return bool(lines) and len(lines) % 2 == 0 and all(map(str.strip, lines))

    def _query_single_address(self, so_name, address):
        lines, err = self._invoke_addr2line(so_name, (address,))
        if err is not None:
            log_debug(f"{so_name} cannot be parsed by addr2line, error: {err}.")
            self.warning(
                so_name,
                f"{so_name} cannot be parsed by addr2line, error: {type(err).__name__}.",
            )
            return None, err
        if not self._valid_symbols(lines):
            log_debug(f"Invalid addr2line output for {so_name} at {address}.")
            return None, None
        return tuple(lines), None

    def get_source_location(self, so_name, address):
        symbols = self._resolve_binary_addresses(so_name, [address])
        return list(symbols.get(address, ()))

    @staticmethod
    def _split_batch_groups(lines):
        headers, groups = [], []
        for line in lines:
            if _ADDR_LINE_RE.fullmatch(line.strip()):
                headers.append(int(line, 16))
                groups.append([])
            elif groups:
                groups[-1].append(line)
            else:
                return [], []
        return headers, groups

    @classmethod
    def _parse_batch_output(cls, addresses, lines):
        headers, groups = cls._split_batch_groups(lines)
        if headers != addresses or not all(map(cls._valid_symbols, groups)):
            return None
        return dict(zip(headers, map(tuple, groups)))

    @staticmethod
    def _can_batch_chunk(chunk):
        return len(chunk) > 1 and min(chunk) >= 0

    def _query_batch(self, binary_path, chunk):
        if not self._can_batch_chunk(chunk):
            return None
        lines, error = self._invoke_addr2line(binary_path, chunk, with_addr=True)
        if error is not None:
            log_debug(f"Batch addr2line failed for {binary_path}: {error}.")
            return None
        symbols = self._parse_batch_output(chunk, lines)
        if symbols is None:
            log_debug(f"Invalid batch addr2line output for {binary_path}.")
        return symbols

    @staticmethod
    def _remaining_timeout_budget(remaining, error):
        if isinstance(error, subprocess.TimeoutExpired):
            return remaining - 1
        if isinstance(error, OSError) and error.errno in (
            errno.ENOENT,
            errno.EACCES,
            errno.EPERM,
            errno.EISDIR,
            errno.ENOEXEC,
            errno.ENOTDIR,
        ):
            return 0
        return remaining

    def _fallback_single_chunk(self, binary_path, chunk, cache, remaining):
        for address in chunk:
            lines, error = self._query_single_address(binary_path, address)
            if lines:
                cache[address] = lines
                remaining = self.MAX_SINGLE_TIMEOUTS
                continue
            remaining = self._remaining_timeout_budget(remaining, error)
            if not remaining:
                log_debug(
                    f"Stopping addr2line queries for {binary_path} in this file "
                    f"after {type(error).__name__}."
                )
                break
        return remaining

    def _missing_chunks(self, addresses, cache):
        missing = [addr for addr in addresses if addr not in cache]
        size = max(1, self.ADDR2LINE_BATCH_SIZE)
        for offset in range(0, len(missing), size):
            yield missing[offset : offset + size]

    def _resolve_uncached(self, binary_path, addresses, cache):
        remaining = self.MAX_SINGLE_TIMEOUTS
        for chunk in self._missing_chunks(addresses, cache):
            symbols = self._query_batch(binary_path, chunk)
            if symbols:
                cache.update(symbols)
                remaining = self.MAX_SINGLE_TIMEOUTS
                continue
            remaining = self._fallback_single_chunk(
                binary_path, chunk, cache, remaining
            )
            if not remaining:
                break

    def _resolve_binary_addresses(self, binary_path, addresses):
        with self._get_binary_lock(binary_path):
            cache = self._symbol_cache.setdefault(binary_path, {})
            self._resolve_uncached(binary_path, addresses, cache)
            return {addr: cache[addr] for addr in addresses if addr in cache}

    @staticmethod
    def _number_stack_line(line, numbers):
        if line.endswith("Ignore\n"):
            yield f"#{next(numbers):02d} {' ' * ADDR_LEN_HEX} Ignore\n"
        elif line.startswith("### "):
            for frame in line.splitlines():
                yield f"#{next(numbers):02d}{frame[3:]}\n"
        else:
            yield line

    @classmethod
    def file_lines_add_stack_num(cls, file_lines):
        numbered = []
        numbers = count()
        for line in file_lines:
            if line.startswith("Thread "):
                numbers = count()
            numbered.extend(cls._number_stack_line(line, numbers))
        return numbered

    @staticmethod
    def _format_source_lines(all_func, stack_addr, so_name):
        if not all_func:
            return ""
        chunks = []
        indent = " " * len(stack_addr)
        for i in range(0, len(all_func) - 1, 2):
            prefix = stack_addr if i == 0 else indent
            chunks.append(
                f"### {prefix} {all_func[i]} in {all_func[i + 1]} from {so_name}\n"
            )
        return "".join(chunks)

    def _get_line_with_addr2line(self, binary_path, address, stack_addr, so_name):
        all_func = self.get_source_location(binary_path, address)
        return self._format_source_lines(all_func, stack_addr, so_name)

    @staticmethod
    def _check_binary_file(binary_path):
        try:
            mode = os.stat(binary_path).st_mode
        except (OSError, ValueError) as error:
            if isinstance(error, (ValueError, FileNotFoundError, NotADirectoryError)):
                return False
            if error.errno in (
                errno.ENOENT,
                errno.ENOTDIR,
                errno.ENAMETOOLONG,
                errno.ELOOP,
            ):
                return False
            return None
        return any(
            (
                stat.S_ISREG(mode),
                stat.S_ISBLK(mode),
                stat.S_ISCHR(mode),
                stat.S_ISSOCK(mode),
            )
        )

    def _scan_binary_paths(self, candidates):
        cacheable = True
        for candidate in candidates:
            valid = self._check_binary_file(candidate)
            if valid:
                return candidate, cacheable
            if valid is None:
                cacheable = False
        return "", cacheable

    def _find_in_symbol_path(self, so_name):
        candidates = (os.path.join(path, so_name) for path in self.symbol_path)
        path = self._cached_lookup(self._binary_path_cache, so_name, candidates)
        if not path:
            self.warning(so_name, f"{so_name} not found in symbol_path directory.")
        return path

    def _resolve_binary_path(self, binary_path, delta_addr, maps_addr_binary_path):
        so_name = os.path.basename(binary_path)
        if self.symbol_path:
            return so_name, self._find_in_symbol_path(so_name)
        path = maps_addr_binary_path.get(str_to_hex(delta_addr), binary_path)
        if not self._cached_lookup(self._binary_valid_cache, path, (path,)):
            self.warning(so_name, f"{path} does not exist.")
            return so_name, ""
        return so_name, path

    def _probe_elf_type(self, binary_path):
        cmd = f"LC_ALL=C {self.__readelf} -h -- {shlex.quote(binary_path)}"
        try:
            ok, output = run_cmd_output(cmd, timeout=ADDR2LINE_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as error:
            log_warning(f"Failed to run readelf for {binary_path}: {error}.")
            return None
        if not ok:
            log_warning(f"Failed to read the ELF header of {binary_path}.")
            return None
        match = _ELF_TYPE_RE.search(output)
        if not match:
            log_warning(f"Could not determine the ELF type of {binary_path}.")
            return None
        return match.group(1) == "EXEC"

    def _is_exec_binary(self, binary_path):
        with self._get_binary_lock(binary_path):
            if binary_path in self._exec_cache:
                return self._exec_cache[binary_path]
            is_exec = self._probe_elf_type(binary_path)
            if is_exec is not None:
                self._exec_cache[binary_path] = is_exec
            return is_exec

    def _prepare_frame(self, index, line, file_lines, maps_addr_binary_path):
        line_num, stack_addr, delta_addr, raw_bin = line.split()[:4]
        file_lines[index] = line.replace(line_num, "###", 1)
        so_name, binary_path = self._resolve_binary_path(
            raw_bin, delta_addr, maps_addr_binary_path
        )
        return binary_path, stack_addr, delta_addr, so_name

    @staticmethod
    def _symbol_address(stack_addr, delta_addr, is_exec):
        base = 0 if is_exec else str_to_hex(delta_addr)
        return str_to_hex(stack_addr) - base

    def parse_line(self, index, line, file_lines, maps_addr_binary_path):
        binary_path, stack_addr, delta_addr, so_name = self._prepare_frame(
            index, line, file_lines, maps_addr_binary_path
        )
        if not binary_path:
            return False
        is_exec = self._is_exec_binary(binary_path)
        if is_exec is None:
            return False
        address = self._symbol_address(stack_addr, delta_addr, is_exec)
        line_with_addr = self._get_line_with_addr2line(
            binary_path, address, stack_addr, so_name
        )
        if line_with_addr:
            file_lines[index] = line_with_addr
        return True

    @staticmethod
    def _add_mapping(line, mappings):
        fields = line.split()
        if len(fields) != 6 or not fields[-1].startswith("/"):
            return
        start = fields[0].split("-")[0]
        if is_hexadecimal(start):
            mappings[str_to_hex(start)] = fields[-1]

    @classmethod
    def get_maps_addr_binary_path(cls, file_lines):
        mappings = {}
        in_maps = False
        for line in file_lines:
            if line.startswith("["):
                in_maps = line.startswith("[map")
            elif in_maps:
                cls._add_mapping(line, mappings)
        return mappings

    def _read_file_lines(self, stackcore_file):
        try:
            with open(stackcore_file, "r", encoding="utf-8") as fp:
                file_lines = fp.readlines()
        except OSError as e:
            self.error(e)
            return None
        if not file_lines:
            self.error(f"The {stackcore_file} file is empty.")
            return None
        return file_lines

    def _read_stackcore_lines(self, stackcore_file):
        if not os.path.basename(stackcore_file).startswith("stackcore"):
            log_error(f"The {stackcore_file} file is not in stackcore format.")
            return None
        if not self.check_tool_exists():
            return None
        return self._read_file_lines(stackcore_file)

    @staticmethod
    def _normalize_stack_frame_line(line):
        normalized = _MULTI_SPACE_RE.sub(" ", line.strip())
        match = _STACK_FRAME_RE.match(normalized)
        if not match:
            return None
        if is_hexadecimal(match.group(1)) and is_hexadecimal(match.group(2)):
            return normalized
        return None

    def _scan_stack_line(self, index, line, in_stack, parse_tasks):
        if not in_stack:
            return line.startswith("[stack]")
        if line.startswith("["):
            return False
        normalized = self._normalize_stack_frame_line(line)
        if normalized is not None:
            parse_tasks.append((index, normalized))
        return True

    def _collect_parse_tasks(self, file_lines, count):
        in_stack = False
        parse_tasks = []
        for index, line in enumerate(file_lines):
            if self.file:
                out_progress_bar(count, index)
            in_stack = self._scan_stack_line(index, line, in_stack, parse_tasks)
        return parse_tasks

    def _resolve_frames_batched(self, parse_tasks, file_lines, maps_addr_binary_path):
        pending = {}
        for index, line in parse_tasks:
            binary_path, stack_addr, delta_addr, so_name = self._prepare_frame(
                index, line, file_lines, maps_addr_binary_path
            )
            if binary_path:
                pending.setdefault(binary_path, []).append(
                    (index, stack_addr, delta_addr, so_name)
                )
        for binary_path, frames in pending.items():
            self._resolve_binary_frames(binary_path, frames, file_lines)

    def _resolve_binary_frames(self, binary_path, frames, file_lines):
        is_exec = self._is_exec_binary(binary_path)
        if is_exec is None:
            return
        by_address = {}
        for index, stack_addr, delta_addr, so_name in frames:
            address = self._symbol_address(stack_addr, delta_addr, is_exec)
            by_address.setdefault(address, []).append((index, stack_addr, so_name))
        symbols = self._resolve_binary_addresses(binary_path, by_address)
        for address, lines in symbols.items():
            self._apply_resolved_frames(by_address[address], lines, file_lines)

    def _apply_resolved_frames(self, frames, lines, file_lines):
        for index, stack_addr, so_name in frames:
            file_lines[index] = self._format_source_lines(lines, stack_addr, so_name)

    def start_parse_file(self, stackcore_file, count=0):
        """Parsing a single file"""
        file_lines = self._read_stackcore_lines(stackcore_file)
        if file_lines is None:
            return False
        maps_addr_binary_path = (
            {} if self.symbol_path else self.get_maps_addr_binary_path(file_lines)
        )
        if self.file:
            count = len(file_lines)
        parse_tasks = self._collect_parse_tasks(file_lines, count)
        self._resolve_frames_batched(parse_tasks, file_lines, maps_addr_binary_path)
        file_lines = self.file_lines_add_stack_num(file_lines)
        return self.write_res_file(stackcore_file, file_lines)

    def save_file_result(self, stackcore_file, count, num):
        ret = self.start_parse_file(stackcore_file, count)
        out_progress_bar(count, num)
        if not ret:
            log_error(f"Failed to analyze the '{stackcore_file}' file.")
        return ret

    @staticmethod
    def _collect_file_tasks(stackcore_dirs):
        num = 0
        file_tasks = []
        for dirs, _, files in stackcore_dirs:
            for file_name in files:
                if not file_name.endswith(".txt"):
                    # Same rule as the denominator: only .txt is parsed, and a
                    # skipped file must not advance the progress numerator.
                    continue
                num += 1
                file_tasks.append((os.path.join(dirs, file_name), num))
        return file_tasks

    @staticmethod
    def _harvest_file_futures(futures):
        results = []
        for stackcore_file, future in futures:
            try:
                results.append(future.result())
            except Exception as e:  # noqa: BLE001
                log_error(
                    f"Failed to analyze the '{stackcore_file}' file, error detail: {e}."
                )
        return any(results)

    def _run_file_tasks(self, file_tasks, count):
        max_workers = max(1, min(self.PARSE_FILE_WORKERS, len(file_tasks)))
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                (path, pool.submit(self.save_file_result, path, count, num))
                for path, num in file_tasks
            ]
            return self._harvest_file_futures(futures)

    def run(self, stack_core_path, count=0):
        stackcore_dirs = f.walk_dir(stack_core_path)
        if not stackcore_dirs or not self.check_tool_exists():
            return False
        file_tasks = self._collect_file_tasks(stackcore_dirs)
        success = self._run_file_tasks(file_tasks, count) if file_tasks else False
        out_progress_bar(count, count)
        return success
