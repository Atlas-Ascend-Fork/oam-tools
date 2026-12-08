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

# ruff: noqa: E501, S607, PLR0915, PLR6301, PLR1722  # test mock methods, partial paths, long lines

# pylint: disable=protected-access,redefined-outer-name,attribute-defined-outside-init,unused-argument,broad-exception-caught,unused-import,unused-variable,redefined-builtin,reimported,no-member,function-redefined,possibly-used-before-assignment,no-self-argument,too-many-function-args,unexpected-keyword-arg,no-value-for-parameter  # pytest fixture/mock/cleanup patterns

import json
import os
from pathlib import Path
import struct
import subprocess
import sys

import pytest
from testcase.conftest import (
    ASYS_SRC_PATH,
    ut_root_path,
    great_bin,
    create_dir,
    check_atrace_file,
)

from collect.trace import collect_trace, ParseTrace
from testcase.conftest import AssertTest


def setup_module():
    print("TestAtraceCollect ut test start.")  # noqa: T201  # test diagnostic output


def teardown_module():
    print("TestAtraceCollect ut test finish.")  # noqa: T201  # test diagnostic output


class TestAtraceCollect(AssertTest):
    def setup_method(self):
        pass

    def teardown_method(self):
        pass

    @pytest.mark.parametrize(
        "directory, source_name, result_name",
        [
            ("logs", "trace.bin", "trace.txt"),
            ("logs.bin", "trace.bin", "trace.txt"),
            ("logs", "capture.bin.001.bin", "capture.bin.001.txt"),
        ],
    )
    def test_parse_preserves_path_before_suffix(
        self, tmp_path, directory, source_name, result_name
    ):
        trace_dir = tmp_path / directory
        trace_dir.mkdir()
        source = trace_dir / source_name
        result = trace_dir / result_name
        great_bin(str(source))

        self.assertTrue(ParseTrace().start_parse_file(str(source), count=1, num=1))

        self.assertTrue(check_atrace_file(str(result)))
        self.assertTrue(not source.exists())
        self.assertTrue(list(trace_dir.iterdir()) == [result])

    def test_atrace_collect_success(self, mocker):
        create_dir(os.path.join(ut_root_path, "data", "dfx", "atrace"))
        great_bin(os.path.join(ut_root_path, "data", "dfx", "atrace", "test.bin"))
        collect_trace(os.path.join(ut_root_path, "data"))
        self.assertTrue(
            check_atrace_file(
                os.path.join(ut_root_path, "data", "dfx", "atrace", "test.txt")
            )
        )

    def test_get_struct_data_failed(self, mocker):
        mocker.patch("struct.unpack", Exception("mock error"))
        parse_trace = ParseTrace()
        try:
            parse_trace.get_struct_data("test", 1, "s")
        except ValueError as e:
            self.assertTrue(
                "Unable to parse data, check whether the version matches or whether the file content is complete"
                in str(e)
            )
        else:
            self.assertTrue(False)

    def test_get_res_data_failed(self, mocker):
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )
        parse_trace = ParseTrace()
        with open(data_file, "rb") as fp:
            try:
                parse_trace.get_res_data(fp, 0.1)
            except ValueError as e:
                self.assertTrue(
                    "Unable to parse data, check whether the version matches or whether the file content is complete"
                    in str(e)
                )
            else:
                self.assertTrue(False)

    @pytest.mark.parametrize(
        "struct_data, log_data",
        [
            (
                [
                    [0x1, "3"],
                ],
                "check the version",
            ),
            ([[0xD928, "2"], ["0", "0", "0", "0"]], "check trace type"),
            (
                [[0xD928, "2"], ["0", "0", "0", 0], [10000, 10], [1], [2], [], []],
                "is incomplete and cannot be parsed",
            ),
            (
                [[0xD928, "2"], ["0", "0", "0", 0], [-100, 10000], [1], [2], [], []],
                "which may cause data loss",
            ),
        ],
    )
    def test_parse_ctrl_head_failed(self, struct_data, log_data, mocker, caplog):
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )
        parse_trace = ParseTrace(is_file=True)
        mocker.patch.object(parse_trace, "get_struct_data", side_effect=struct_data)
        with open(data_file, "rb") as fp:
            try:
                parse_trace.parse_ctrl_head(fp, data_file)
            except ValueError as e:
                self.assertTrue(f"{log_data}" in str(e))
            else:
                if "which may cause data loss" not in log_data:
                    self.assertTrue(False)

    def test_parse_msg_data_failed(self):
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )

        parse_trace = ParseTrace(is_file=True)
        with open(data_file, "rb") as fp:
            try:
                parse_trace.parse_msg_data(fp, ["item_name", 8, 0, 1], 2)
            except ValueError as e:
                self.assertTrue(
                    "The data type or data length is incorrect and cannot be parsed"
                    in str(e)
                )
            else:
                self.assertTrue(False)

    @pytest.mark.parametrize("item_type", [9, 99, 200])
    def test_parse_msg_data_unsupported_item_type(self, item_type):
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )
        parse_trace = ParseTrace(is_file=True)
        with open(data_file, "rb") as fp:
            try:
                parse_trace.parse_msg_data(fp, ["item_name", item_type, 0, 1], 2)
            except ValueError as e:
                self.assertTrue(
                    f"The data type item_name(type {item_type}) is not supported"
                    in str(e)
                )
            except TypeError as e:
                raise AssertionError(f"TypeError raised: {e}") from e
            else:
                raise AssertionError(
                    f"item_type={item_type} did not raise, UNPACK table may cover it"
                )

    def test_parse_data_segment_failed(self, mocker):
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )
        parse_trace = ParseTrace(is_file=True)
        mocker.patch.object(parse_trace, "parse_ctrl_head", return_value=(0, 0, 0))
        mocker.patch.object(parse_trace, "parse_struct_segment", return_value=dict())
        with open(data_file, "rb") as fp:
            try:
                parse_trace.parse_data_segment(fp, data_file)
            except ValueError as e:
                self.assertTrue(
                    "Failed to parse the data, check whether the file is complete"
                    in str(e)
                )
            else:
                self.assertTrue(False)

    def test_parse_file_not_found(self, caplog):
        parse_trace = ParseTrace(is_file=True)
        parse_trace.parse("test.log")
        self.assertTrue("The test.log cannot be read or cannot be found" in caplog.text)

    def test_parse_value_error_logged_in_batch_mode(self, caplog):
        # collect_trace() builds ParseTrace() with is_file=False, where
        # self.error() is a no-op. parse() must still log the ValueError
        # so a version-mismatched .bin is not silently skipped on collect.
        data_file = os.path.join(
            ut_root_path,
            "data/atrace/trace_17965_17965_20240302100542653636/stackcore_tracer_35_12345_2024.bin",
        )
        parse_trace = ParseTrace()
        with open(data_file, "rb") as fp:
            try:
                parse_trace.parse_msg_data(fp, ["item_name", 200, 0, 1], 2)
            except ValueError:
                parse_trace.parse(data_file)
            else:
                raise AssertionError("fixture did not raise as expected")
        self.assertTrue("Parse" in caplog.text and "failed" in caplog.text)


def _timezone_trace_bytes(version, offset):
    # Field layout is the same as write_ctrl_head/write_struct_segment in
    # the native trace fixture generator. These are controlled Host inputs.
    control = struct.pack(
        "<5IiQ", 0xD928, version, 0, 120, 36, offset, 1715252892000000000
    )
    control += struct.pack("<QQ", 1000000 if version == 3 else 0, 0)
    structures = struct.pack("<I36x", 1)
    structures += struct.pack("<32sIB3x", b"counter_record", 1, 0)
    structures += struct.pack("<32sBBH4x", b"counter", 6, 0, 4)
    data = struct.pack("<4I", 20, 4, 1, 0)
    data += struct.pack("<QI?B2xI", 1000000000, 4, False, 0, 42)
    return control + structures + data


def _trace_timezone_environment(analyzer_zone):
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    environment["PYTHONPATH"] = str(Path(ASYS_SRC_PATH).resolve())
    environment["TZ"] = analyzer_zone
    return environment


@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize("analyzer_zone", ["UTC0", "SGT-8", "EST5"])
@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (0, "2024-05-09 11:08:13.000"),
        (480, "2024-05-09 19:08:13.000"),
        (-300, "2024-05-09 06:08:13.000"),
        (330, "2024-05-09 16:38:13.000"),
    ],
)
def test_native_trace_timestamp_uses_recorded_zone(
    version, analyzer_zone, offset, expected, tmp_path
):
    trace_file = tmp_path / "controlled_trace.bin"
    original = _timezone_trace_bytes(version, offset)
    trace_file.write_bytes(original)
    # A fresh interpreter imports the complete native package without pytest's
    # device/conftest mocks; the environment supplies the analyzer's real TZ.
    code = (
        "import json,sys; from collect.trace import ParseTrace; "
        "print(json.dumps(ParseTrace(is_file=True).parse(sys.argv[1])))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(trace_file)],
        env=_trace_timezone_environment(analyzer_zone),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert (
        json.loads(result.stdout.splitlines()[-1])
        == expected + " counter_record: counter[42]\n"
    )
    assert trace_file.read_bytes() == original


@pytest.mark.parametrize("version", [2, 3])
@pytest.mark.parametrize(
    ("offset", "expected"),
    [
        (480, "2024-05-09 19:08:13.000"),
        (-300, "2024-05-09 06:08:13.000"),
    ],
)
def test_native_trace_analyze_keeps_recorded_zone(version, offset, expected, tmp_path):
    trace_file = tmp_path / "controlled_trace.bin"
    original = _timezone_trace_bytes(version, offset)
    trace_file.write_bytes(original)
    output = tmp_path / "output"
    output.mkdir()
    # Configure the native analysis command as existing analyze UTs do.
    # Device auto-detection belongs to asys.main(), whose RC guard rejects
    # analyze; this file-analysis regression must run on either CI host type.
    code = (
        "import sys; from argparse import Namespace; "
        "from analyze import AsysAnalyze; from params import ParamDict; "
        "from common.task_common import create_out_timestamp_dir; "
        "ParamDict().set_env_type('EP'); "
        "ParamDict().set_args(Namespace(subparser_name='analyze', r='trace', "
        "path=None, file=sys.argv[1], output=sys.argv[2], exe_file=None, "
        "core_file=None, symbol=None, symbol_path=None, reg=0, d=0)); "
        "create_out_timestamp_dir(); assert AsysAnalyze().run()"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(trace_file), str(output)],
        env=_trace_timezone_environment("UTC0"),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    texts = list(output.rglob("controlled_trace.txt"))
    assert len(texts) == 1
    assert texts[0].read_text() == expected + " counter_record: counter[42]\n"
    assert trace_file.read_bytes() == original


@pytest.mark.parametrize("offset", [-1440, 1440, -(2**31), 2**31 - 1])
def test_native_trace_rejects_invalid_recorded_offset(offset, tmp_path):
    trace_file = tmp_path / "invalid_offset.bin"
    original = _timezone_trace_bytes(3, offset)
    trace_file.write_bytes(original)
    code = (
        "import json,sys; from collect.trace import ParseTrace; "
        "print(json.dumps(ParseTrace(is_file=True).parse(sys.argv[1])))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(trace_file)],
        env=_trace_timezone_environment("UTC0"),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.splitlines()[-1]) == ""
    assert trace_file.read_bytes() == original


def test_parse_data_segment_decrements_txt_size_across_fields(monkeypatch):
    import io
    import struct
    from collect.trace import ParseTrace
    from collect.trace.trace_collect import TRACE_STRUCT_FIELD_TYPE_UINT32

    parser = ParseTrace(is_file=True)
    struct_dict = {
        1: {
            "struct_name": "pair_record",
            "item_lists": [
                ["a", TRACE_STRUCT_FIELD_TYPE_UINT32, 0, 4],
                ["b", TRACE_STRUCT_FIELD_TYPE_UINT32, 0, 4],
            ],
        }
    }
    monkeypatch.setattr(parser, "parse_ctrl_head", lambda fp, tf: (0, 0, 0))
    monkeypatch.setattr(parser, "parse_struct_segment", lambda fp: struct_dict)

    seg_head = struct.pack("<4I", 0, 8, 1, 0)
    payload = struct.pack("<II", 10, 0xDEADBEEF)

    # txt_size=4 covers only field 'a'; field 'b' must not read the 4 padding bytes.
    rec_head = struct.pack("<QI?B2x", 0, 4, False, 1)
    out = parser.parse_data_segment(io.BytesIO(seg_head + rec_head + payload), "t.bin")
    assert "a[10]" in out
    assert "b[]" in out
    assert "3735928559" not in out

    # txt_size=6 leaves only 2 bytes for 4-byte field 'b' -> must raise ValueError.
    rec_head_trunc = struct.pack("<QI?B2x", 0, 6, False, 1)
    with pytest.raises(ValueError):
        parser.parse_data_segment(
            io.BytesIO(seg_head + rec_head_trunc + payload), "t.bin"
        )
