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
"""Regression for issue #582: dtype substring matching in convert_bin_file_to_npy.

``ConstManager.VALID_DTYPES`` keeps ``hifloat4`` (key 41) before
``hifloat4_scale`` (key 42). The old code iterated the list in that order for
both dtype inference and file-name stripping, so ``op.hifloat4_scale.data.bin``
was matched by ``hifloat4`` first: ``original_dtype`` was reported as
``hifloat4`` and the output became ``op_scale.data.float32.npy`` with the
``_scale`` suffix leaking into the stem.

The contract under test: match the longest dtype substring first, and strip
only the matched dtype once, so ``hifloat4_scale`` keeps its full name while
``hifloat4`` and ordinary dtypes behave as before.
"""

from pathlib import Path

import pytest

from ms_interface.aic_error_info import AicErrorInfo
from ms_interface.dump_data_parser import DumpDataParser

_ORIGINAL_DTYPE_MARKER = "Original bin file dtype "


def _convert(tmp_path, file_name, dest_dtype="float32"):
    """Run the production conversion on a one-element bin file."""
    dump_path = tmp_path / file_name
    dump_path.write_bytes(b"\x00\x00\x80\x3f")
    parser = DumpDataParser(str(dump_path), AicErrorInfo(), dest_dtype, str(tmp_path))
    result = parser.convert_bin_file_to_npy()
    return result, parser


def _original_dtype_from_warning(result):
    """Read the inferred original dtype from the existing mismatch warning."""
    assert _ORIGINAL_DTYPE_MARKER in result, result
    return result.split(_ORIGINAL_DTYPE_MARKER, 1)[1].split(" is different", 1)[0]


def test_hifloat4_scale_matches_longest_dtype(tmp_path):
    # 旧行为：original_dtype 被 hifloat4 抢先命中，产物变成 op_scale.data.float32.npy
    result, parser = _convert(tmp_path, "op.hifloat4_scale.data.bin")
    assert _original_dtype_from_warning(result) == "hifloat4_scale"
    assert [Path(path).name for path in parser.bin_data_list] == ["op.data.float32.npy"]
    assert (tmp_path / "op.data.float32.npy").exists()


def test_hifloat4_plain_dtype_unchanged(tmp_path):
    result, parser = _convert(tmp_path, "op.hifloat4.data.bin")
    assert _original_dtype_from_warning(result) == "hifloat4"
    assert [Path(path).name for path in parser.bin_data_list] == ["op.data.float32.npy"]


@pytest.mark.parametrize(
    "file_name,dest_dtype,expected_output",
    [
        ("op.float32.data.bin", "float16", "op.data.float16.npy"),
        ("op.float16.data.bin", "float32", "op.data.float32.npy"),
        ("op.int8.data.bin", "float16", "op.data.float16.npy"),
    ],
)
def test_ordinary_dtype_unchanged(tmp_path, file_name, dest_dtype, expected_output):
    # 普通 dtype 无前缀冲突，保持原有推断与文件名剥离行为
    result, parser = _convert(tmp_path, file_name, dest_dtype=dest_dtype)
    expected_dtype = file_name.split(".")[1]
    assert _original_dtype_from_warning(result) == expected_dtype
    assert [Path(path).name for path in parser.bin_data_list] == [expected_output]
