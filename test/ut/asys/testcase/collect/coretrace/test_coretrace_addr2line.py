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

# ruff: noqa: E501  # the fake addr2line body is a shell one-liner

import errno
import os
import stat
import threading
import time

import pytest
from collect.coretrace.coretrace_collect import ParseCoreTrace, ParseData
from testcase.conftest import AssertTest


def _write_noisy_addr2line(directory, stderr_bytes):
    """A stand-in for addr2line that writes line-folded noise to stderr.

    The folding matters: without newlines the noise would join the trailing
    "main" and an exact-output assertion could not tell DEVNULL from STDOUT.
    """
    path = os.path.join(str(directory), "addr2line")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("#!/bin/sh\n")
        if stderr_bytes:
            handle.write(
                f'head -c {stderr_bytes} /dev/zero | tr "\\0" "x" | fold -w 64 >&2\n'
            )
        handle.write('echo "main"\n')
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class TestCoreTraceAddr2line(AssertTest):
    @pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
    def test_noisy_addr2line_does_not_block_the_collector(self, tmp_path):
        # stderr used to be a PIPE nobody drained: once addr2line had more than
        # a pipe buffer of diagnostics it blocked in write(stderr) while the
        # collector blocked in readlines(stdout), hanging the whole run.
        exe = _write_noisy_addr2line(tmp_path, 128 * 1024)
        result = {}

        def call():
            result["out"] = ParseCoreTrace.run_addr2line([exe, "-e", "/bin/ls", "0x1"])

        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        worker.join(timeout=8)

        assert not worker.is_alive(), "run_addr2line blocked on an undrained stderr"
        # Exact output: switching DEVNULL back to STDOUT would put the folded
        # diagnostics into stdout and this no longer holds.
        assert result["out"] == ["main\n"], result["out"][:5]

    @pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
    def test_quiet_addr2line_keeps_its_output(self, tmp_path):
        exe = _write_noisy_addr2line(tmp_path, 0)
        out = ParseCoreTrace.run_addr2line([exe, "-e", "/bin/ls", "0x1"])

        assert out == ["main\n"], out

    @pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX-only")
    def test_child_is_fully_reaped_before_returning(self):
        """Without reaping the child, its output would never arrive.

        #955 检视意见后 run_addr2line 走 run_timed（communicate 等待，退出
        即已回收）：只有子进程被完整回收（且无孤儿），stdout 才能完整到达，
        返回行列表与旧 readlines 契约一致。
        """
        out = ParseCoreTrace.run_addr2line(["echo", "main"])
        assert out == ["main\n"], out


def _write_fake_addr2line(directory, log_file, mode="normal"):
    """Create a POSIX shell stand-in for GNU addr2line (-Cifps -e <bin> -a <addrs...>)."""
    path = os.path.join(str(directory), "addr2line")
    script = f"""#!/bin/sh
bin=""
addrs=""
count=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        -e)
            shift
            bin="$1"
            ;;
        -a|-Cifps|-*)
            ;;
        *)
            addrs="$addrs $1"
            count=$((count + 1))
            ;;
    esac
    shift
done
printf "%s%s\\n" "$bin" "$addrs" >> "{log_file}"
mode="{mode}"
if [ "$mode" = "missing_binary" ] && [ ! -e "$bin" ]; then
    exit 1
fi
if [ "$mode" = "empty_batch" ] && [ "$count" -gt 1 ]; then
    exit 1
fi
if [ "$mode" = "non_addr_batch" ] && [ "$count" -gt 1 ]; then
    echo "unexpected_plain_line"
    exit 0
fi
base=$(basename "$bin")
idx=0
for addr in $addrs; do
    idx=$((idx + 1))
    val=$((addr))
    if [ "$mode" = "mismatch_batch" ] && [ "$count" -gt 1 ] && [ "$idx" -eq 2 ]; then
        printf "0x%016x: wrong_addr at bad.c:1\\n" $((val + 4096))
        continue
    fi
    printf "0x%016x: sym_%s_%s at src.c:10\\n" "$val" "$base" "$addr"
    if [ "$addr" = "0x10" ]; then
        printf " (inlined by) outer_%s at main.c:42\\n" "$base"
    fi
    if [ "$mode" = "truncate_batch" ] && [ "$count" -gt 1 ]; then
        exit 0
    fi
done
"""
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(script)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


def _make_parser_with_fake_bin(tmp_path, mode="normal", symbol_path=None):
    bin_dir = tmp_path / f"bin_{mode}"
    bin_dir.mkdir(exist_ok=True)
    log_file = tmp_path / f"addr2line_{mode}.log"
    _write_fake_addr2line(bin_dir, log_file, mode=mode)
    parser = ParseCoreTrace(symbol_path)
    return parser, bin_dir, log_file


def _read_call_log(log_file):
    if not log_file.exists():
        return []
    return [
        line.strip()
        for line in log_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
def test_batch_addr2line_dedups_addresses_and_preserves_inlines(tmp_path, monkeypatch):
    lib_a = tmp_path / "liba.so"
    lib_b = tmp_path / "libb.so"
    lib_a.write_text("", encoding="utf-8")
    lib_b.write_text("", encoding="utf-8")

    parser, bin_dir, log_file = _make_parser_with_fake_bin(tmp_path, mode="normal")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    lines = [
        "Signal 11 pid 100\n",
        f"00400000-00401000 {lib_a}\n",
        f"00500000-00502000 {lib_b}\n",
        "00600000-00601000 /dev/uburma0\n",
        "00700000-00701000 /tmp/gone (deleted)\n",
        "PID 100 TGID 100 comm worker0\n",
        "#0 00400010\n",
        "#1 00400024\n",
        "#2 00500104\n",
        "[<0>] kernel_entry\n",
        "PID 101 TGID 100 comm worker1\n",
        "#0 00400010\n",
        "#1 00400024\n",
        "#2 00500104\n",
        "#3 00500204\n",
        "#4 not_hex\n",
        "#5 00999999\n",
    ]
    core_file = tmp_path / "coretrace_sample"
    core_file.write_text("".join(lines), encoding="utf-8")

    assert parser.start_parse_file(str(core_file)) is True

    calls = _read_call_log(log_file)
    # Two distinct binaries -> two batched subprocesses instead of 7 per-frame calls.
    assert len(calls) == 2, calls
    assert calls[0] == f"{lib_a} 0x10 0x20"
    assert calls[1] == f"{lib_b} 0x100 0x200"

    output = core_file.read_text(encoding="utf-8")
    expected_fragments = [
        "Signal 11 pid 100\n",
        "00700000-00701000 /tmp/gone (deleted)\n",
        "\nPID 100 TGID 100 comm worker0\n",
        f"0x400010    0x0000000000000010: sym_liba.so_0x10 at src.c:10    {lib_a}\n",
        f"0x400010    (inlined by) outer_liba.so at main.c:42    {lib_a}\n",
        f"0x400024    0x0000000000000020: sym_liba.so_0x20 at src.c:10    {lib_a}\n",
        f"0x500104    0x0000000000000100: sym_libb.so_0x100 at src.c:10    {lib_b}\n",
        "[<0>] kernel_entry\n",
        f"0x500204    0x0000000000000200: sym_libb.so_0x200 at src.c:10    {lib_b}\n",
        "#4 not_hex\n",
    ]
    for fragment in expected_fragments:
        assert fragment in output, f"Missing {fragment!r} in:\n{output}"
    assert "uburma" not in output
    assert "999999" not in output


@pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
def test_chunked_batch_respects_batch_size(tmp_path, monkeypatch):
    lib_a = tmp_path / "libchunk.so"
    lib_a.write_text("", encoding="utf-8")
    parser, bin_dir, log_file = _make_parser_with_fake_bin(tmp_path, mode="normal")
    parser.ADDR2LINE_BATCH_SIZE = 3
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    lines = [
        "Signal 11 pid 1\n",
        f"00400000-00410000 {lib_a}\n",
        "PID 1 TGID 1 comm t\n",
    ]
    for idx in range(7):
        lines.append(f"#0 {0x400000 + idx * 0x10:08x}\n")

    output = parser.parse_file(lines, count=0)
    calls = _read_call_log(log_file)
    assert len(calls) == 3, calls
    assert calls[0].split()[1:] == ["0x0", "0x10", "0x20"]
    assert calls[1].split()[1:] == ["0x30", "0x40", "0x50"]
    assert calls[2].split()[1:] == ["0x60"]
    for idx in range(7):
        assert f"sym_libchunk.so_{hex(idx * 0x10)}" in output


@pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
@pytest.mark.parametrize(
    "mode", ["truncate_batch", "mismatch_batch", "empty_batch", "non_addr_batch"]
)
def test_batch_failure_modes_fall_back_safely_per_address(tmp_path, monkeypatch, mode):
    lib_a = tmp_path / "libfallback.so"
    lib_a.write_text("", encoding="utf-8")
    parser, bin_dir, log_file = _make_parser_with_fake_bin(tmp_path, mode=mode)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    lines = [
        "Signal 11 pid 1\n",
        f"00400000-00410000 {lib_a}\n",
        "PID 1 TGID 1 comm t\n",
        "#0 00400010\n",
        "#1 00400024\n",
        "#2 00400034\n",
    ]
    output = parser.parse_file(lines, count=0)
    calls = _read_call_log(log_file)
    # 1 failed batch + 3 single-address fallback calls.
    assert len(calls) == 4, (mode, calls)
    assert f"sym_libfallback.so_0x10 at src.c:10    {lib_a}" in output
    assert f"(inlined by) outer_libfallback.so at main.c:42    {lib_a}" in output
    assert f"sym_libfallback.so_0x20 at src.c:10    {lib_a}" in output
    assert f"sym_libfallback.so_0x30 at src.c:10    {lib_a}" in output


@pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
def test_missing_binary_short_circuits_after_batch_and_single_probe(
    tmp_path, monkeypatch
):
    missing_lib = tmp_path / "does_not_exist.so"
    parser, bin_dir, log_file = _make_parser_with_fake_bin(
        tmp_path, mode="missing_binary"
    )
    parser.ADDR2LINE_BATCH_SIZE = 3
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    lines = [
        "Signal 11 pid 1\n",
        f"00400000-00410000 {missing_lib}\n",
        "PID 1 TGID 1 comm t\n",
    ]
    for idx in range(7):
        lines.append(f"#0 {0x400000 + idx * 0x10:08x}\n")

    output = parser.parse_file(lines, count=0)
    calls = _read_call_log(log_file)
    # Batch 1 + single probe -> both empty on missing file -> remaining chunks skipped.
    assert len(calls) == 2, calls
    for idx in range(7):
        addr = 0x400000 + idx * 0x10
        assert f"0x{addr:x}    {hex(idx * 0x10)}    {missing_lib}\n" in output


def test_batch_e2big_and_value_error_fallback(monkeypatch, caplog):
    parser = ParseCoreTrace(None)
    monkeypatch.setattr(parser, "warn_missing", lambda _path: None)
    calls = []

    def fake_run_e2big(cmd):
        calls.append(cmd)
        if len(cmd) > 6:
            raise OSError(errno.E2BIG, "Argument list too long")
        delta = cmd[-1]
        return [f"0x{int(delta, 16):016x}: fn_{delta} at a.c:1\n"]

    monkeypatch.setattr(parser, "run_addr2line", fake_run_e2big)
    lines = [
        "00400000-00410000 /bin/e2big\n",
        "#0 00400010\n",
        "#1 00400024\n",
    ]
    out = parser.parse_file(lines, count=0)
    assert len(calls) == 3
    assert "fn_0x10" in out and "fn_0x20" in out
    assert "failed, error detail" not in caplog.text

    # ValueError on batch and first element must NOT short-circuit remaining addresses.
    parser2 = ParseCoreTrace(None)
    monkeypatch.setattr(parser2, "warn_missing", lambda _path: None)

    def fake_run_value_error(cmd):
        if len(cmd) > 6 or cmd[-1] == "0x10":
            raise ValueError("bad utf-8")
        return ["0x0000000000000020: good_fn at b.c:2\n"]

    monkeypatch.setattr(parser2, "run_addr2line", fake_run_value_error)
    out2 = parser2.parse_file(lines, count=0)
    assert "0x400010    0x10    /bin/e2big\n" in out2
    assert "good_fn at b.c:2    /bin/e2big\n" in out2


def test_binary_path_and_symbol_lookup_caching(tmp_path, monkeypatch):
    sym_empty = tmp_path / "sym_empty"
    sym_hit = tmp_path / "sym_hit"
    sym_empty.mkdir()
    sym_hit.mkdir()
    (sym_hit / "libused.so").write_text("", encoding="utf-8")

    exists_calls = []
    real_exists = os.path.exists

    def spy_exists(path):
        exists_calls.append(path)
        return real_exists(path)

    monkeypatch.setattr(os.path, "exists", spy_exists)

    parser = ParseCoreTrace([str(sym_empty), str(sym_hit)])
    addr_calls = []

    def fake_run(cmd):
        addr_calls.append(cmd)
        deltas = cmd[5:]
        return [f"0x{int(d, 16):016x}: fn_{d} at x.c:1\n" for d in deltas]

    monkeypatch.setattr(parser, "run_addr2line", fake_run)

    lines = ["Signal 11 pid 1\n"]
    for idx in range(40):
        base = 0x1000000 + idx * 0x10000
        lines.append(f"{base:08x}-{base + 0x1000:08x} /usr/lib64/libunused_{idx}.so\n")
    lines.append("02000000-02002000 /usr/lib64/libused.so\n")
    lines.append("03000000-03002000 /usr/lib64/libmissing.so\n")
    lines.append("PID 1 TGID 1 comm app\n")
    for _ in range(10):
        lines.append("#0 02000010\n")
        lines.append("#1 02000024\n")
    lines.append("#2 03000014\n")

    out1 = parser.parse_file(lines, count=0)
    # Unused libraries must never trigger os.path.exists.
    assert not any("libunused_" in path for path in exists_calls), exists_calls
    # libused.so checked once in sym_empty (miss) + once in sym_hit (hit).
    assert sum("libused.so" in path for path in exists_calls) == 2
    # libmissing.so checked once in sym_empty, once in sym_hit, once at fallback path.
    assert sum("libmissing.so" in path for path in exists_calls) == 3
    assert len(addr_calls) == 2

    # Parsing a second identical file reuses both binary-path and symbol caches.
    exists_before = len(exists_calls)
    addr_before = len(addr_calls)
    out2 = parser.parse_file(lines, count=0)
    assert out2 == out1
    assert len(exists_calls) == exists_before
    assert len(addr_calls) == addr_before
    assert parser.get_binary_path("/usr/lib64/libused.so") == str(
        sym_hit / "libused.so"
    )


def test_parse_data_bisect_handles_overlaps_boundaries_and_dynamic_maps(monkeypatch):
    data = ParseData()
    assert data.lookup(0x1000) is None

    # Empty binary name and degenerate intervals are ignored, while overlapping
    # intervals keep insertion-order precedence.
    data.add_mapping("", 0x1000, 0x2000)
    data.add_mapping("/bin/first", 0x1000, 0x1000)
    data.add_mapping("/bin/first", 0x2000, 0x5000)
    data.add_mapping("/bin/second", 0x3000, 0x4000)

    assert data.lookup(0x1500) is None
    assert data.lookup(0x2500) == ("/bin/first", 0x1000)
    assert data.lookup(0x3500) == ("/bin/first", 0x1000)
    assert data.lookup(0x4500) == ("/bin/first", 0x1000)
    assert data.lookup(0x5000) is None

    # Direct mutation adding a new binary refreshes the index automatically.
    data.maps["/bin/third"] = [(0x8000, 0x9000)]
    assert data.lookup(0x8100) == ("/bin/third", 0x8000)

    # Interleaved map lines in a file update base_addr for subsequent frames.
    parser = ParseCoreTrace(None)
    monkeypatch.setattr(parser, "warn_missing", lambda _path: None)
    monkeypatch.setattr(
        parser,
        "run_addr2line",
        lambda cmd: [f"0x{int(d, 16):016x}: fn_{d} at f.c:1\n" for d in cmd[5:]],
    )
    interleaved = [
        "00410000-00420000 /bin/dyn\n",
        "#0 00410100\n",
        "00400000-00410000 /bin/dyn\n",
        "#0 00410100\n",
    ]
    out = parser.parse_file(interleaved, count=0)
    assert "0x410100    0x0000000000000100: fn_0x100 at f.c:1    /bin/dyn\n" in out
    assert "0x410100    0x0000000000010100: fn_0x10100 at f.c:1    /bin/dyn\n" in out


def test_parse_data_direct_maps_mutations_invalidate_index(monkeypatch):
    data = ParseData()
    assert isinstance(data.maps, dict)

    # 1. In-place list append after prior lookup() must index the new interval
    #    and recompute base_addr for existing intervals of the same binary.
    data.maps.setdefault("/bin/a", []).append((0x2000, 0x3000))
    assert isinstance(data.maps["/bin/a"], list)
    assert data.lookup(0x2100) == ("/bin/a", 0x2000)
    assert data.lookup(0x1100) is None

    data.maps["/bin/a"].append((0x1000, 0x2000))
    assert data.lookup(0x1100) == ("/bin/a", 0x1000)
    assert data.lookup(0x2100) == ("/bin/a", 0x1000)

    # Clean repeated lookups must not rebuild the index.
    rebuilds = []
    orig_rebuild = data._rebuild_index

    def spy_rebuild():
        rebuilds.append(True)
        return orig_rebuild()

    monkeypatch.setattr(data, "_rebuild_index", spy_rebuild)
    assert data.lookup(0x1100) == ("/bin/a", 0x1000)
    assert data.lookup(0x2100) == ("/bin/a", 0x1000)
    assert rebuilds == []

    # 2. Existing-key replacement (len(maps) unchanged).
    data.maps["/bin/a"] = [(0x5000, 0x6000)]
    assert isinstance(data.maps["/bin/a"], list)
    assert data.lookup(0x5100) == ("/bin/a", 0x5000)
    assert data.lookup(0x2100) is None
    assert data.lookup(0x1100) is None
    assert len(rebuilds) == 1

    # 3. Key swap (delete one key, insert another -> len(maps) unchanged).
    del data.maps["/bin/a"]
    data.maps["/bin/b"] = [(0x7000, 0x8000)]
    assert data.lookup(0x7100) == ("/bin/b", 0x7000)
    assert data.lookup(0x5100) is None
    assert len(rebuilds) == 2

    # 4. Same-length dict reassignment wraps the new dict and its per-binary lists.
    data.maps = {"/bin/c": [(0x9000, 0xA000)]}
    assert isinstance(data.maps, dict)
    assert isinstance(data.maps["/bin/c"], list)
    assert data.lookup(0x9100) == ("/bin/c", 0x9000)
    assert data.lookup(0x7100) is None
    assert len(rebuilds) == 3

    # Subsequent in-place list append on the reassigned dict still invalidates.
    data.maps["/bin/c"].append((0x8000, 0x9000))
    assert data.lookup(0x8100) == ("/bin/c", 0x8000)
    assert data.lookup(0x9100) == ("/bin/c", 0x8000)
    assert len(rebuilds) == 4


def test_parse_data_list_mutators_invalidate_index():
    data = ParseData()
    data.maps["/bin/a"] = [(0x4000, 0x5000)]
    assert data.lookup(0x4100) == ("/bin/a", 0x4000)

    data.maps["/bin/a"].extend([(0x3000, 0x4000)])
    assert data.lookup(0x3100) == ("/bin/a", 0x3000)

    data.maps["/bin/a"].insert(0, (0x2000, 0x3000))
    assert data.lookup(0x4100) == ("/bin/a", 0x2000)

    data.maps["/bin/a"][0] = (0x1000, 0x2000)
    assert data.lookup(0x1100) == ("/bin/a", 0x1000)
    assert data.lookup(0x2100) is None

    data.maps["/bin/a"] += [(0x6000, 0x7000)]
    assert data.lookup(0x6100) == ("/bin/a", 0x1000)

    data.maps["/bin/a"].reverse()
    assert data.lookup(0x6100) == ("/bin/a", 0x1000)
    data.maps["/bin/a"].sort()
    assert data.lookup(0x1100) == ("/bin/a", 0x1000)

    data.maps["/bin/a"].remove((0x1000, 0x2000))
    assert data.lookup(0x1100) is None
    assert data.lookup(0x4100) == ("/bin/a", 0x3000)

    assert data.maps["/bin/a"].pop() == (0x6000, 0x7000)
    assert data.lookup(0x6100) is None

    del data.maps["/bin/a"][0]
    assert data.lookup(0x3100) is None
    assert data.lookup(0x4100) == ("/bin/a", 0x4000)

    data.maps["/bin/a"] *= 0
    assert data.lookup(0x4100) is None

    data.maps["/bin/a"].append((0x4000, 0x5000))
    assert data.lookup(0x4100) == ("/bin/a", 0x4000)
    data.maps["/bin/a"].clear()
    assert data.lookup(0x4100) is None
    data.maps["/bin/a"].clear()


def test_parse_data_dict_mutators_and_instance_isolation():
    data = ParseData()
    data.maps.update({"/bin/u": [(0xA000, 0xB000)]})
    assert data.lookup(0xA100) == ("/bin/u", 0xA000)

    data.maps.update([("/bin/u", [(0xB000, 0xC000)])], bin_kw=[(0xC000, 0xD000)])
    assert data.lookup(0xA100) is None
    assert data.lookup(0xB100) == ("/bin/u", 0xB000)
    assert data.lookup(0xC100) == ("bin_kw", 0xC000)

    with pytest.raises(TypeError):
        data.maps.update({}, {})

    data.maps |= {"/bin/u": [(0xD000, 0xE000)]}
    assert data.lookup(0xD100) == ("/bin/u", 0xD000)
    assert data.lookup(0xB100) is None

    # Non-list immutable sequence value stays unwrapped while still invalidating.
    data.maps["/bin/tuple"] = ((0xE000, 0xF000),)
    assert isinstance(data.maps["/bin/tuple"], tuple)
    assert data.lookup(0xE100) == ("/bin/tuple", 0xE000)

    # Aliasing a list within the same ParseData stays tracked.
    data.maps["/bin/u_alias"] = data.maps["/bin/u"]
    assert data.maps["/bin/u_alias"] is data.maps["/bin/u"]

    # Copying a list across ParseData instances detaches dirty flags cleanly.
    other = ParseData()
    other.maps["/bin/other"] = data.maps["/bin/u"]
    assert other.lookup(0xD100) == ("/bin/other", 0xD000)
    other.maps["/bin/other"].append((0x1000, 0x2000))
    assert other.lookup(0x1100) == ("/bin/other", 0x1000)
    assert data.lookup(0x1100) is None

    # Existing setdefault does not clobber; pop missing with default leaves state intact.
    assert data.maps.setdefault("/bin/u", []) == [(0xD000, 0xE000)]
    assert data.maps.pop("/bin/missing", "fallback") == "fallback"
    assert data.maps.pop("/bin/u") == [(0xD000, 0xE000)]
    assert data.lookup(0xD100) == ("/bin/u_alias", 0xD000)

    popped_key, _ = data.maps.popitem()
    assert popped_key not in data.maps
    data.maps.clear()
    data.maps.clear()
    assert data.lookup(0xE100) is None

    data.maps = data.maps
    assert isinstance(data.maps, dict)


def test_parse_addr_src_line_reflects_direct_maps_mutations(monkeypatch):
    parser = ParseCoreTrace(None)
    monkeypatch.setattr(parser, "warn_missing", lambda _path: None)
    monkeypatch.setattr(
        parser,
        "run_addr2line",
        lambda cmd: [f"0x{int(cmd[-1], 16):016x}: fn_{cmd[-1]} at m.c:1\n"],
    )
    data = ParseData()
    data.maps = {"/bin/a": [(0x2000, 0x3000)]}
    assert "fn_0x100" in parser.parse_addr_src_line(0x2100, data, 0)
    assert parser.parse_addr_src_line(0x1100, data, 0) == ""

    data.maps["/bin/a"].append((0x1000, 0x2000))
    assert "fn_0x100" in parser.parse_addr_src_line(0x1100, data, 0)
    assert "fn_0x1100" in parser.parse_addr_src_line(0x2100, data, 0)

    data.maps["/bin/a"] = [(0x5000, 0x6000)]
    assert parser.parse_addr_src_line(0x2100, data, 0) == ""
    assert "fn_0x100 at m.c:1    /bin/a\n" in parser.parse_addr_src_line(
        0x5100, data, 0
    )

    data.maps = {"/bin/b": [(0x7000, 0x8000)]}
    assert parser.parse_addr_src_line(0x5100, data, 0) == ""
    assert "fn_0x100 at m.c:1    /bin/b\n" in parser.parse_addr_src_line(
        0x7100, data, 0
    )


def test_run_bounds_worker_threads_and_handles_worker_errors(tmp_path, monkeypatch):
    for idx in range(8):
        (tmp_path / f"coretrace_{idx}").write_text(
            "Signal 11 pid 1\n", encoding="utf-8"
        )
    (tmp_path / "ignored.txt").write_text("ignored\n", encoding="utf-8")

    parser = ParseCoreTrace(None)
    parser.PARSE_FILE_WORKERS = 2
    monkeypatch.setattr(parser, "check_tool_exists", lambda: True)

    state_lock = threading.Lock()
    active = 0
    peak = 0
    processed = []

    def slow_parse(coretrace_file, _count=0):
        nonlocal active, peak
        with state_lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.03)
            if coretrace_file.endswith("coretrace_0"):
                raise OSError("simulated read error")
            if coretrace_file.endswith("coretrace_1"):
                return False
            with state_lock:
                processed.append(os.path.basename(coretrace_file))
            return True
        finally:
            with state_lock:
                active -= 1

    monkeypatch.setattr(parser, "start_parse_file", slow_parse)

    assert parser.run(str(tmp_path), count=8) is True
    assert peak <= 2, f"Expected <= 2 concurrent workers, saw {peak}"
    assert len(processed) == 6

    # Directory with no coretrace* files returns False without spawning workers.
    empty_dir = tmp_path / "no_coretrace"
    empty_dir.mkdir()
    (empty_dir / "other.log").write_text("x\n", encoding="utf-8")
    assert parser.run(str(empty_dir), count=0) is False

    # When every coretrace file fails, run() returns False.
    fail_dir = tmp_path / "all_fail"
    fail_dir.mkdir()
    (fail_dir / "coretrace_fail").write_text("Signal 11\n", encoding="utf-8")
    monkeypatch.setattr(parser, "start_parse_file", lambda *_args: False)
    assert parser.run(str(fail_dir), count=1) is False


@pytest.mark.skipif(os.name != "posix", reason="needs a shell stand-in binary")
def test_run_end_to_end_reuses_symbol_cache_across_files(tmp_path, monkeypatch):
    lib_a = tmp_path / "libshared.so"
    lib_a.write_text("", encoding="utf-8")
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    content = (
        "Signal 11 pid 10\n"
        f"00400000-00410000 {lib_a}\n"
        "PID 10 TGID 10 comm worker\n"
        "#0 00400010\n"
        "#1 00400024\n"
    )
    for idx in range(4):
        (trace_dir / f"coretrace_{idx}").write_text(content, encoding="utf-8")

    parser, bin_dir, log_file = _make_parser_with_fake_bin(tmp_path, mode="normal")
    parser.PARSE_FILE_WORKERS = 4
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    assert parser.run(str(trace_dir), count=4) is True
    calls = _read_call_log(log_file)
    # Concurrent workers synchronize per binary and reuse the symbol cache across
    # all 4 files with a single batched addr2line subprocess.
    assert len(calls) == 1, calls
    for idx in range(4):
        written = (trace_dir / f"coretrace_{idx}").read_text(encoding="utf-8")
        assert f"sym_libshared.so_0x10 at src.c:10    {lib_a}" in written
        assert f"sym_libshared.so_0x20 at src.c:10    {lib_a}" in written


def test_file_mode_progress_bar_spans_parsing_and_symbolization(tmp_path, monkeypatch):
    """In --file mode, progress advances across both line parsing and addr2line chunks."""
    import collect.coretrace.coretrace_collect as coretrace_mod

    lib_a = tmp_path / "libprog.so"
    lib_a.write_bytes(b"")
    parser, bin_dir, _ = _make_parser_with_fake_bin(tmp_path, mode="normal")
    parser.file = str(tmp_path / "coretrace_single")
    parser.ADDR2LINE_BATCH_SIZE = 2
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    ratios = []
    monkeypatch.setattr(
        coretrace_mod,
        "out_progress_bar",
        lambda total, num: ratios.append(num / total) if total else None,
    )

    lines = [
        f"00400000-00401000 {lib_a}\n",
        "PID 1 TGID 1 comm app\n",
        "#0 00400010\n",
        "#1 00400024\n",
        "#2 00400034\n",
        "#3 00400044\n",
    ]
    out = parser.parse_file(lines, count=len(lines))
    assert "sym_libprog.so_0x10" in out
    assert "sym_libprog.so_0x40" in out
    assert parser.lock is ParseCoreTrace.lock
    # Parsing phase stays strictly <= 0.5; symbolization chunks advance 0.5 -> 1.0.
    assert any(r < 0.5 for r in ratios), ratios
    assert any(0.5 < r < 1.0 for r in ratios), ratios
    assert ratios[-1] == 1.0, ratios
    assert ratios == sorted(ratios), ratios

    # File with no frames to symbolize still reaches 100%.
    ratios.clear()
    parser.parse_file(["Signal 11 pid 1\n", "PID 1 TGID 1 comm app\n"], count=2)
    assert ratios[-1] == 1.0, ratios


def test_run_logs_failing_file_path_on_worker_exception(tmp_path, monkeypatch):
    """Concurrent run() errors must identify which coretrace file failed."""
    import collect.coretrace.coretrace_collect as coretrace_mod

    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    bad_file = trace_dir / "coretrace_bad"
    bad_file.write_text("Signal 11 pid 1\n", encoding="utf-8")

    parser = ParseCoreTrace(symbol=None)
    monkeypatch.setattr(parser, "check_tool_exists", lambda: True)

    def _boom(*_args, **_kwargs):
        raise RuntimeError("injected failure")

    monkeypatch.setattr(parser, "save_file_result", _boom)
    errors = []
    monkeypatch.setattr(coretrace_mod, "log_error", errors.append)

    assert parser.run(str(trace_dir), count=1) is False
    assert any(str(bad_file) in msg and "injected failure" in msg for msg in errors), (
        errors
    )
