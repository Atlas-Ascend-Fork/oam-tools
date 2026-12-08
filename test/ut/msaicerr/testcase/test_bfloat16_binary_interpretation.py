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

import json

import numpy as np
import pytest
from ms_interface import dump_data_parser as module
from ms_interface.aic_error_info import AicErrorInfo
from ms_interface.dump_data_parser import DumpDataParser
from ms_interface.utils import AicErrException


class RegisteredBfloatNumpy:
    """CPU extension double that decodes real bytes without patching global NumPy."""

    def __init__(self):
        self.events = []

    def __getattr__(self, name):
        return getattr(np, name)

    def dtype(self, value):
        if value == "bfloat16":
            self.events.append("dtype")
            return "registered_bfloat16"
        return np.dtype(value)

    def fromfile(self, filename, dtype):
        if dtype != "registered_bfloat16":
            return np.fromfile(filename, dtype=dtype)
        self.events.append("read")
        return (np.fromfile(filename, dtype=np.uint16).astype(np.uint32) << 16).view(
            np.float32
        )


@pytest.fixture
def registered_bfloat(mocker):
    proxy = RegisteredBfloatNumpy()
    mocker.patch.object(module, "np", proxy)

    def register():
        proxy.events.append("register")
        return True

    mocker.patch.object(DumpDataParser, "_register_ext_dtype", side_effect=register)
    return proxy


def test_bfloat16_converter_preserves_binary_values(registered_bfloat, tmp_path):
    source = tmp_path / "values.bfloat16.bin"
    source.write_bytes(bytes.fromhex("803f00c0003f"))
    parser = DumpDataParser(str(source), AicErrorInfo(), dest_dtype="bfloat16")
    parser.convert_bin_file_to_npy()
    assert registered_bfloat.events == ["register", "dtype", "read"]
    np.testing.assert_array_equal(np.load(parser.bin_data_list[0]), [1, -2, 0.5])


@pytest.mark.parametrize(
    "payload,expected",
    [
        ("803f00c0003f", "Max: 1.0, Min: -2.0"),
        ("", "Max: N/A"),
        ("807fc07f", "NaN/INF values present"),
    ],
)
def test_bfloat16_summary_values_empty_and_nonfinite(
    registered_bfloat, tmp_path, payload, expected
):
    source = tmp_path / "values.bin"
    source.write_bytes(bytes.fromhex(payload))
    result = DumpDataParser._summary_tensor_without_dtype(str(source), "bfloat16")
    assert registered_bfloat.events == ["register", "dtype", "read"]
    assert expected in result


def test_missing_extension_converter_reports_error(mocker, tmp_path):
    mocker.patch.object(DumpDataParser, "_register_ext_dtype", return_value=False)
    source = tmp_path / "values.bin"
    source.write_bytes(b"")
    parser = DumpDataParser(str(source), AicErrorInfo(), dest_dtype="bfloat16")
    with pytest.raises(AicErrException):
        parser.convert_bin_file_to_npy()
    assert not parser.bin_data_list


def test_missing_extension_summary_has_explicit_diagnostic(mocker):
    mocker.patch.object(DumpDataParser, "_register_ext_dtype", return_value=False)
    assert (
        "bfloat16ext is not installed"
        in DumpDataParser._summary_tensor_without_dtype("unused.bin", "bfloat16")
    )


def test_bfloat16_binary_preserves_real_values_when_extension_is_available(tmp_path):
    pytest.importorskip("bfloat16ext")
    source = tmp_path / "values.bfloat16.bin"
    source.write_bytes(bytes.fromhex("803f00c0003f"))
    parser = DumpDataParser(str(source), AicErrorInfo(), dest_dtype="bfloat16")
    parser.convert_bin_file_to_npy()
    data = np.load(parser.bin_data_list[0]).view(np.dtype("bfloat16"))
    np.testing.assert_array_equal(data.astype(np.float32), [1, -2, 0.5])
    assert data.tobytes() == source.read_bytes()


def test_bfloat16_build_data_stats_preserves_binary_values(registered_bfloat, tmp_path):
    source = tmp_path / "values.bin"
    source.write_bytes(bytes.fromhex("803f00c0003f"))
    parser = DumpDataParser(str(source), AicErrorInfo())
    stats = parser._build_data_stats(
        str(source), np.array([], dtype=np.int8), "undefined", None
    )
    bf16_entries = [e for e in stats if e["Possible_dtype"] == "bfloat16"]
    assert len(bf16_entries) == 1
    summary = bf16_entries[0]["summary"]
    assert summary["max"] == pytest.approx(1.0)
    assert summary["min"] == pytest.approx(-2.0)
    assert summary["mean"] == pytest.approx(-1.0 / 6.0)
    assert isinstance(summary["max"], float)
    assert registered_bfloat.events == ["register", "dtype", "read"]
    json.dumps(stats, allow_nan=False)


def test_bfloat16_build_data_stats_serializes_nonfinite_values(
    registered_bfloat, tmp_path
):
    source = tmp_path / "nonfinite.bin"
    source.write_bytes(bytes.fromhex("807fc07f"))
    parser = DumpDataParser(str(source), AicErrorInfo())
    stats = parser._build_data_stats(
        str(source), np.array([], dtype=np.int8), "undefined", None
    )
    bf16_entries = [e for e in stats if e["Possible_dtype"] == "bfloat16"]
    assert len(bf16_entries) == 1
    summary = bf16_entries[0]["summary"]
    assert summary["max"] == "nan"
    assert summary["min"] == "nan"
    json.dumps(stats, allow_nan=False)


def test_bfloat16_known_dtype_converts_in_summary_stat_entry(tmp_path):
    class _FakeBfloat16Array:
        size = 3
        dtype = "bfloat16"

        def __init__(self):
            self.converted_to = None

        def astype(self, target_dtype):
            self.converted_to = target_dtype
            return np.array([1.0, -2.0, 0.5], dtype=target_dtype)

    fake_arr = _FakeBfloat16Array()
    parser = DumpDataParser(str(tmp_path / "known.bin"), AicErrorInfo())
    stats = parser._build_data_stats(
        str(tmp_path / "known.bin"), fake_arr, "bfloat16", "registered_bfloat16"
    )
    assert fake_arr.converted_to is np.float32
    assert len(stats) == 1
    assert stats[0]["Possible_dtype"] == "bfloat16"
    summary = stats[0]["summary"]
    assert summary["max"] == pytest.approx(1.0)
    assert summary["min"] == pytest.approx(-2.0)
    assert summary["mean"] == pytest.approx(-1.0 / 6.0)
    assert summary["std"] == pytest.approx(float(np.std([1.0, -2.0, 0.5])))
    json.dumps(stats, allow_nan=False)


def test_bfloat16_chunked_stats_avoid_full_copy_and_match_numpy(monkeypatch):
    values = np.array(
        [1.0, -2.0, 0.5, 4.25, -3.5, 0.0, 7.5, -1.25, 2.5, -6.0], dtype=np.float32
    )

    class _ChunkTrackedBfloat16Array:
        dtype = "bfloat16"
        ndim = 1

        def __init__(self, data, record):
            self._data = data
            self._record = record
            self.size = data.size

        def __getitem__(self, item):
            return _ChunkTrackedBfloat16Array(self._data[item], self._record)

        def astype(self, target_dtype):
            self._record.append(self.size)
            return self._data.astype(target_dtype)

    chunk_sizes = []
    monkeypatch.setattr(DumpDataParser, "_BFLOAT16_STAT_CHUNK_SIZE", 4)
    tracked = _ChunkTrackedBfloat16Array(values, chunk_sizes)

    entry = DumpDataParser._summary_stat_entry("bfloat16", tracked)
    assert chunk_sizes == [4, 4, 2]
    assert entry is not None
    summary = entry["summary"]
    assert summary["max"] == pytest.approx(float(np.max(values)))
    assert summary["min"] == pytest.approx(float(np.min(values)))
    assert summary["mean"] == pytest.approx(float(np.mean(values, dtype=np.float64)))
    assert summary["std"] == pytest.approx(float(np.std(values, dtype=np.float64)))
    json.dumps(entry, allow_nan=False)


@pytest.mark.parametrize(
    "values,exp_max,exp_min,exp_mean,exp_std",
    [
        (
            np.array([1.0, 2.0, np.nan, -3.0, 4.0], dtype=np.float16),
            "nan",
            "nan",
            "nan",
            "nan",
        ),
        (
            np.array([1.0, 2.0, np.inf, -3.0, 4.0], dtype=np.float16),
            "inf",
            -3.0,
            "inf",
            "nan",
        ),
        (
            np.array([1.0, np.inf, -np.inf, 2.0, 3.0], dtype=np.float16),
            "inf",
            "-inf",
            "nan",
            "nan",
        ),
    ],
)
def test_bfloat16_chunked_stats_handle_nonfinite_across_chunks(
    monkeypatch, values, exp_max, exp_min, exp_mean, exp_std
):
    monkeypatch.setattr(DumpDataParser, "_BFLOAT16_STAT_CHUNK_SIZE", 2)
    entry = DumpDataParser._summary_stat_entry("bfloat16", values)
    assert entry is not None
    summary = entry["summary"]
    assert summary["max"] == exp_max
    assert summary["min"] == exp_min
    assert summary["mean"] == exp_mean
    assert summary["std"] == exp_std
    json.dumps(entry, allow_nan=False)
