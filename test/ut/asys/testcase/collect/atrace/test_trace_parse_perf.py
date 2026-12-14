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

from datetime import datetime
import io
import struct
import threading

import pytest

import collect.trace.trace_collect as tc
from collect.trace.trace_collect import ParseTrace
from testcase.conftest import TRACE_DOUBLE_DOT_RE, TRACE_LINE_TS_RE


BASE_REAL_TIME = 1715252892000000000


def _build_struct_segment(structs):
    buf = bytearray(struct.pack("<I36x", len(structs)))
    for struct_type, struct_name, items in structs:
        buf += struct.pack("<32sIB3x", struct_name.encode(), len(items), struct_type)
        for name, item_type, item_mode, item_len in items:
            buf += struct.pack(
                "<32sBBH4x", name.encode(), item_type, item_mode, item_len
            )
    return bytes(buf)


def _build_trace_binary(
    structs, records, msg_txt_size, version=2, tz_offset=0, cpu_freq=0
):
    struct_seg = _build_struct_segment(structs)
    data_seg = bytearray(
        struct.pack("<4I", 16 + msg_txt_size, msg_txt_size, len(records), 0)
    )
    for cycle, txt_size, busy, struct_type, payload in records:
        data_seg += struct.pack("<QI?B2x", cycle, txt_size, busy, struct_type) + payload
    ctrl = struct.pack(
        "<5IiQ",
        0xD928,
        version,
        0,
        len(struct_seg),
        len(data_seg),
        tz_offset,
        BASE_REAL_TIME,
    )
    ctrl += struct.pack("<Q8x", cpu_freq) if version == 3 else b"\x00" * 16
    return ctrl + struct_seg + bytes(data_seg)


def test_parse_all_modes_arrays_char_radix_and_empty_struct():
    items = [
        ("ch", tc.TRACE_STRUCT_FIELD_TYPE_CHAR, tc.TRACE_STRUCT_SHOW_MODE_CHAR, 1),
        ("neg", tc.TRACE_STRUCT_FIELD_TYPE_INT16, tc.TRACE_STRUCT_SHOW_MODE_DEC, 2),
        ("tag", tc.TRACE_STRUCT_ARRAY_TYPE_CHAR, tc.TRACE_STRUCT_SHOW_MODE_CHAR, 3),
        ("chex", tc.TRACE_STRUCT_ARRAY_TYPE_CHAR, tc.TRACE_STRUCT_SHOW_MODE_HEX, 3),
        ("cbin", tc.TRACE_STRUCT_ARRAY_TYPE_CHAR, tc.TRACE_STRUCT_SHOW_MODE_BIN, 3),
        ("i8s", tc.TRACE_STRUCT_ARRAY_TYPE_INT8, tc.TRACE_STRUCT_SHOW_MODE_DEC, 3),
        ("u32s", tc.TRACE_STRUCT_ARRAY_TYPE_UINT32, tc.TRACE_STRUCT_SHOW_MODE_HEX, 8),
    ]
    payload = b"a" + struct.pack("<h", -12) + b"xyz" + b"1a2" + b"2b3"
    payload += struct.pack("<3b2I", -1, 0, 7, 16, 255)
    msg_txt_size = len(payload) + 4
    blob = _build_trace_binary(
        [(1, "evt", items), (2, "empty_evt", [])],
        [
            (0, len(payload), False, 1, payload + b"\x00" * 4),
            (1000000, len(payload), True, 1, payload + b"\x00" * 4),
            (2000000, 0, False, 99, b"\x00" * msg_txt_size),
            (3000000, 0, False, 2, b"\x00" * msg_txt_size),
        ],
        msg_txt_size,
    )
    lines = ParseTrace().parse_data_segment(io.BytesIO(blob), "modes.bin").splitlines()
    assert lines == [
        "2024-05-09 11:08:12.000 evt: ch[a], neg[-12], tag[xyz], "
        "chex[0x1a0x2], cbin[0b10b0b11], i8s[-1, 0, 7], u32s[0x10, 0xff]",
        "2024-05-09 11:08:12.003 empty_evt",
    ]


def test_parse_msg_data_bool_array_and_txt_size_bounds():
    parser = ParseTrace()
    bool_item = ["flags", tc.TRACE_STRUCT_BOOL, tc.TRACE_STRUCT_SHOW_MODE_BIN, 2]
    bool_raw = io.BytesIO(struct.pack("<2?", True, False))
    assert parser.parse_msg_data(bool_raw, bool_item, 2) == ("flags[0b1, 0b0], ", 2)

    # Array truncated on an element boundary consumes only complete elements.
    arr_item = ["arr", tc.TRACE_STRUCT_ARRAY_TYPE_UINT32, 0, 12]
    raw = struct.pack("<3I", 10, 20, 30)
    assert parser.parse_msg_data(io.BytesIO(raw), arr_item, 8) == ("arr[10, 20], ", 8)

    # Scalar with item_length > elem_size still reads a single scalar element.
    scalar_item = ["one", tc.TRACE_STRUCT_FIELD_TYPE_UINT32, 0, 8]
    assert parser.parse_msg_data(io.BytesIO(raw), scalar_item, 8) == ("one[10], ", 4)

    with pytest.raises(ValueError, match="data length is incorrect"):
        parser.parse_msg_data(io.BytesIO(raw), arr_item, 6)
    with pytest.raises(ValueError, match="Unable to parse data"):
        parser.parse_msg_data(
            io.BytesIO(b"ab"), ["s", tc.TRACE_STRUCT_ARRAY_TYPE_CHAR, 3, 4], 4
        )


@pytest.mark.parametrize("name,msg_txt_size", [("ov", 4), ("up", 16)])
def test_parse_overflow_txt_size_and_unpadded_last_record(name, msg_txt_size):
    items = [["vals", tc.TRACE_STRUCT_ARRAY_TYPE_UINT32, 0, 8]]
    payload = struct.pack("<2I", 7, 9)
    # msg_txt_size=4 triggers txt_size > msg_txt_size fallback; 16 tests unpadded EOF.
    blob = _build_trace_binary(
        [(1, name, items)], [(0, 8, False, 1, payload)], msg_txt_size
    )
    assert ParseTrace().parse_data_segment(io.BytesIO(blob), f"{name}.bin") == (
        f"2024-05-09 11:08:12.000 {name}: vals[7, 9]\n"
    )


def test_timestamp_cache_hits_and_rounding(monkeypatch):
    calls = []
    real_dt = datetime

    class CountingDateTime(datetime):
        @classmethod
        def fromtimestamp(cls, timestamp, tz=None):
            calls.append(timestamp)
            return real_dt.fromtimestamp(timestamp, tz=tz)

    monkeypatch.setattr(tc, "datetime", CountingDateTime)
    items = [["v", tc.TRACE_STRUCT_FIELD_TYPE_UINT32, 0, 4]]
    val = struct.pack("<I", 1)
    # 200 events over 2s plus microsecond carry-over at .999999999 and .000999900.
    records = [(i * 5_000_000, 4, False, 1, val) for i in range(200)]
    records += [(999_999_999, 4, False, 1, val), (999_900, 4, False, 1, val)]
    blob = _build_trace_binary(
        [(1, "ts", items)], records, 4, version=3, tz_offset=480, cpu_freq=1000000
    )
    lines = ParseTrace().parse_data_segment(io.BytesIO(blob), "ts.bin").splitlines()
    assert (len(lines), len(calls)) == (202, 2)
    assert lines[200].startswith("2024-05-09 19:08:13.000 ts:")
    assert lines[201].startswith("2024-05-09 19:08:12.001 ts:")
    assert all(TRACE_LINE_TS_RE.match(line) for line in lines)
    assert not any(TRACE_DOUBLE_DOT_RE.search(line) for line in lines)


def test_timestamp_cache_eviction_across_seconds():
    items = [["v", tc.TRACE_STRUCT_FIELD_TYPE_UINT32, 0, 4]]
    val = struct.pack("<I", 1)
    total = tc.TS_CACHE_MAX_SIZE + 5
    records = [(sec * 1_000_000_000, 4, False, 1, val) for sec in range(total)]
    blob = _build_trace_binary([(1, "ev", items)], records, 4)
    lines = ParseTrace().parse_data_segment(io.BytesIO(blob), "ev.bin").splitlines()
    assert len(lines) == total
    assert lines[0].startswith("2024-05-09 11:08:12.000 ev:")
    assert lines[-1].startswith("2024-05-09 11:09:20.000 ev:")


def _make_concurrency_harness(file_count):
    lock = threading.Lock()
    state = {"active": 0, "peak": 0, "finished": 0, "held": False}
    release_slow = threading.Event()
    progress_log = []

    def fake_start_parse(_self, _trace_file, count=0, num=0):
        with lock:
            is_held = not state["held"]
            state["held"] = True
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        if is_held:
            assert release_slow.wait(timeout=10)
        with lock:
            state["active"] -= 1
            state["finished"] += 1
        return True

    def record_progress(count, num):
        with lock:
            progress_log.append((count, num, state["finished"]))
        if num == file_count - 1:
            release_slow.set()

    return state, progress_log, fake_start_parse, record_progress


def test_run_bounds_workers_and_syncs_final_progress(tmp_path, monkeypatch):
    file_count = 16
    for idx in range(file_count):
        (tmp_path / f"trace_{idx:02d}.bin").write_bytes(b"stub")
    state, log, fake_start, record_progress = _make_concurrency_harness(file_count)
    monkeypatch.setattr(ParseTrace, "start_parse_file", fake_start)
    monkeypatch.setattr(tc, "out_progress_bar", record_progress)
    assert ParseTrace(is_file=True).run(str(tmp_path), count=file_count) is True
    assert 2 <= state["peak"] <= tc.MAX_PARSE_WORKERS
    assert log[-1] == (file_count, file_count, file_count)
    assert all(num < count for count, num, _ in log[:-1])


def test_run_reaps_exceptions_and_new_without_init(tmp_path, monkeypatch, caplog):
    for name in ("ok_0.bin", "boom.bin", "ok_1.bin"):
        (tmp_path / name).write_bytes(b"stub")
    parsed = []

    def flaky_start(_self, trace_file, count=0, num=0):
        if trace_file.endswith("boom.bin"):
            raise RuntimeError("injected worker failure")
        parsed.append(trace_file)
        return True

    monkeypatch.setattr(ParseTrace, "start_parse_file", flaky_start)
    bare = object.__new__(ParseTrace)
    bare.error("ignored when is_file missing")
    bare.warning("ignored when is_file missing")
    assert bare.run(str(tmp_path), count=3) is True
    assert len(parsed) == 2
    assert "boom.bin" in caplog.text and "injected worker failure" in caplog.text


def test_parse_char_bytes_rejects_non_ascii_like_legacy_per_byte_decode():
    parser = ParseTrace()
    for item_type in (
        tc.TRACE_STRUCT_FIELD_TYPE_CHAR,
        tc.TRACE_STRUCT_ARRAY_TYPE_CHAR,
    ):
        for mode in (
            tc.TRACE_STRUCT_SHOW_MODE_CHAR,
            tc.TRACE_STRUCT_SHOW_MODE_HEX,
            tc.TRACE_STRUCT_SHOW_MODE_BIN,
        ):
            item = ["c", item_type, mode, 2]
            with pytest.raises(UnicodeDecodeError):
                parser.parse_msg_data(io.BytesIO(b"\xc3\xa9"), item, 2)
    # Multi-byte UTF-8 inside a record buffer must also raise UnicodeDecodeError.
    items = [
        ("tag", tc.TRACE_STRUCT_ARRAY_TYPE_CHAR, tc.TRACE_STRUCT_SHOW_MODE_CHAR, 2)
    ]
    blob = _build_trace_binary([(1, "utf8", items)], [(0, 2, False, 1, b"\xc3\xa9")], 2)
    with pytest.raises(UnicodeDecodeError):
        parser.parse_data_segment(io.BytesIO(blob), "utf8.bin")


def test_large_batch_array_unpack_and_struct_cache_reuse():
    tc._get_array_struct.cache_clear()
    arr_len = 64
    items = [["nums", tc.TRACE_STRUCT_ARRAY_TYPE_UINT32, 0, arr_len * 4]]
    payload = struct.pack(f"<{arr_len}I", *range(arr_len))
    records = [(i * 1000, len(payload), False, 1, payload) for i in range(1500)]
    blob = _build_trace_binary([(1, "bulk", items)], records, len(payload))
    bare = object.__new__(ParseTrace)
    lines = bare.parse_data_segment(io.BytesIO(blob), "bulk.bin").splitlines()
    assert len(lines) == 1500
    assert lines[0].endswith("bulk: nums[" + ", ".join(map(str, range(arr_len))) + "]")
    assert tc._get_array_struct.cache_info().hits >= 1499
