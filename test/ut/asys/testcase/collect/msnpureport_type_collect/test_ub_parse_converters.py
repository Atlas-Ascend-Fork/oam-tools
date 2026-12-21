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
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------

import os
import stat
import struct

import pytest

from collect.msnpureport_type_collect import ub_parse as ub
from common.const import (
    DL_PORT_RX_VL_NUM,
    DSMI_UB_PORT_NUM,
    STATS_ITEM_NUM,
    UBQOS_MAX_SL_NUM,
)


def _raise_os_error(*_args, **_kwargs):
    raise OSError("simulated io failure")


def _pack_port_status(link_status=1, port_values=None):
    ports = port_values or [idx % 4 for idx in range(DSMI_UB_PORT_NUM)]
    return struct.pack(f"I{DSMI_UB_PORT_NUM}I", link_status, *ports)


def _pack_port_perf_test():
    vl = DL_PORT_RX_VL_NUM
    fmt = f"4I{vl}I{vl}I28I4I{vl}I{vl}I28I"
    rx = (
        [0x11223344, 1, 0x10, 2] + list(range(10, 10 + vl)) + list(range(100, 100 + vl))
    )
    tx = (
        [0xAABBCCDD, 3, 0x20, 4] + list(range(20, 20 + vl)) + list(range(200, 200 + vl))
    )
    return struct.pack(fmt, *(rx + [0] * 28 + tx + [0] * 28))


def _pack_ubnl_dfx(count, custom_names=None):
    names = custom_names or {}
    values = [count]
    for idx in range(STATS_ITEM_NUM):
        raw = names.get(idx, f"stat_{idx}".encode("utf-8"))
        values.extend(raw[:64].ljust(64, b"\x00"))
        values.append((1 << 40) + idx)
    return struct.pack("I" + "64BQ" * STATS_ITEM_NUM, *values)


def _pack_acl_entry(plane_id, ue_idx, eid_flag, eids, grp_raw):
    return struct.pack(
        "IH2xB3x4IIBI12x", plane_id, ue_idx, eid_flag, *eids, 2, 1, grp_raw
    )


def _pack_ubtpl_acl(entries, num_override=None, flag_rsv=0x01, end_idx=0x20):
    count = len(entries) if num_override is None else num_override
    return struct.pack("HHI8x", count, flag_rsv, end_idx) + b"".join(entries)


def _pack_sl_to_vl(plane_id=3, num=4):
    values = [plane_id, num]
    for idx in range(UBQOS_MAX_SL_NUM):
        values.extend([idx, (idx * 2) % 16])
    return struct.pack(f"2I{UBQOS_MAX_SL_NUM * 2}H", *values)


def _exec(tmp_path, stem, payload, converter, *extra_args):
    src, dst = tmp_path / f"{stem}.bin", tmp_path / f"{stem}.txt"
    src.write_bytes(payload)
    return converter(str(src), str(dst), *extra_args), dst


class TestUbParseConverters:
    def test_port_status_valid_and_unknown_values(self, tmp_path):
        ports = [99] + [idx % 4 for idx in range(DSMI_UB_PORT_NUM - 1)]
        data = _pack_port_status(link_status=88, port_values=ports)
        ok, txt = _exec(tmp_path, "status", data, ub._convert_ub_port_status)
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert "=== DSMI UB Port Status Data ===" in text
        assert "Unknown status (Value: 88)" in text
        assert "Unknown status (Value: 99)" in text
        assert "35 |" in text

    def test_port_perf_test_valid_and_trailing_bytes(self, tmp_path):
        data = _pack_port_perf_test() + b"\x00" * 16
        ok, txt = _exec(tmp_path, "perf", data, ub._convert_ub_port_perf_test)
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert "RX Total: 0x0000000111223344" in text
        assert "TX Total: 0x00000003AABBCCDD" in text
        assert "15  |25" in text

    def test_ubnl_dfx_valid_edge_counts_and_names(self, tmp_path):
        ok0, txt0 = _exec(
            tmp_path, "dfx0", _pack_ubnl_dfx(0), ub._convert_ub_ubnl_dfx, "Statistic"
        )
        assert ok0 is True
        assert "Reported Count (from struct): 0" in txt0.read_text(encoding="utf-8")

        custom = {0: b"  rx_ok \x00junk", 1: b"   \x00x", 2: b"\x00" * 64}
        data = _pack_ubnl_dfx(STATS_ITEM_NUM, custom)
        ok, txt = _exec(tmp_path, "dfxm", data, ub._convert_ub_ubnl_dfx, "Config Item")
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert "=== MAMI Config Item Data (UBNL DFX) ===" in text
        assert "rx_ok" in text and "Unnamed_Stat" in text
        assert f"stat_{STATS_ITEM_NUM - 1}" in text
        assert str((1 << 40) + STATS_ITEM_NUM - 1) in text

    def test_ubnl_dfx_rejects_count_above_limit(self, tmp_path, caplog):
        data = _pack_ubnl_dfx(STATS_ITEM_NUM + 1)
        ok, txt = _exec(tmp_path, "dfx_bad", data, ub._convert_ub_ubnl_dfx, "Statistic")
        assert ok is False
        assert "Parse error: ubnl_dfx Statistic" in caplog.text
        assert not txt.exists()

    def test_ubmem_daw_known_and_unknown_algorithm(self, tmp_path):
        data = struct.pack("4B", 5, 9, 6, 1)
        ok, txt = _exec(tmp_path, "daw", data, ub._convert_ub_ubmem_daw)
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert "Template ID: 5" in text
        assert "Unknown algorithm (value: 9)" in text

    def test_ubtpl_acl_src_128bit_20bit_and_zero_entries(self, tmp_path):
        entries = [
            _pack_acl_entry(
                1, 2, 0, (0x01020304, 0x11223344, 0x55667788, 0x99AABBCC), 0xFF123456
            ),
            _pack_acl_entry(3, 4, 1, (0xFFFABCDE, 0, 0, 0), 0xAA00007F),
        ]
        data = _pack_ubtpl_acl(entries, flag_rsv=0x03, end_idx=0x40)
        ok, txt = _exec(tmp_path, "acl", data, ub._convert_ub_ubtpl_acl_src)
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert "Return Count: 2 | More Flag: 1" in text
        assert "01020304112233445566778899AABBCC" in text
        assert "ABCDE" in text and str(0x123456) in text

        empty = _pack_ubtpl_acl([], flag_rsv=0, end_idx=0)
        ok0, txt0 = _exec(tmp_path, "acl0", empty, ub._convert_ub_ubtpl_acl_src)
        assert ok0 is True
        assert "Return Count: 0 | More Flag: 0" in txt0.read_text(encoding="utf-8")

    def test_ubtpl_acl_src_short_header_uses_ascii_ge(self, tmp_path, caplog):
        ok, txt = _exec(
            tmp_path, "short_acl", b"\x00" * 10, ub._convert_ub_ubtpl_acl_src
        )
        assert ok is False
        assert "Parse error: ubtpl_acl_src" in caplog.text
        assert ">=16B" in caplog.text and "\u2265" not in caplog.text
        assert not txt.exists()

    def test_ubtpl_acl_src_rejects_truncated_and_over_limit_body(
        self, tmp_path, monkeypatch, caplog
    ):
        entry = _pack_acl_entry(1, 1, 1, (1, 0, 0, 0), 1)
        data = _pack_ubtpl_acl([entry], num_override=50)
        ok, txt = _exec(tmp_path, "trunc_acl", data, ub._convert_ub_ubtpl_acl_src)
        assert ok is False and "Parse error: ubtpl_acl_src" in caplog.text
        assert not txt.exists()

        monkeypatch.setattr(ub, "_MAX_BIN_FILE_SIZE", 128)
        over_data = _pack_ubtpl_acl([entry], num_override=10)
        ok_over, txt_over = _exec(
            tmp_path, "over_acl", over_data, ub._convert_ub_ubtpl_acl_src
        )
        assert ok_over is False and not txt_over.exists()

    def test_sl_to_vl_valid_and_clamped_count(self, tmp_path):
        data = _pack_sl_to_vl(plane_id=7, num=UBQOS_MAX_SL_NUM + 10)
        ok, txt = _exec(tmp_path, "sl", data, ub._convert_ub_sl_to_vl)
        assert ok is True
        text = txt.read_text(encoding="utf-8")
        assert f"Valid Config Num: {UBQOS_MAX_SL_NUM}" in text
        assert "Reserved" not in text

    @pytest.mark.parametrize(
        "converter,args,expected_prefix",
        [
            (ub._convert_ub_port_status, (), "Parse error: port_status"),
            (ub._convert_ub_port_perf_test, (), "Parse error: port_perf_test"),
            (
                ub._convert_ub_ubnl_dfx,
                ("Statistic",),
                "Parse error: ubnl_dfx Statistic",
            ),
            (ub._convert_ub_ubmem_daw, (), "Parse error: ubmem_daw"),
            (ub._convert_ub_sl_to_vl, (), "Parse error: sl_to_vl"),
        ],
    )
    def test_truncated_fixed_binaries_fail_with_parse_error(
        self, tmp_path, caplog, converter, args, expected_prefix
    ):
        ok, txt = _exec(tmp_path, "short", b"\x01\x02", converter, *args)
        assert ok is False and expected_prefix in caplog.text
        assert not txt.exists()

    def test_oversized_and_missing_binaries_rejected(self, tmp_path, caplog):
        big_bin, txt = tmp_path / "huge.bin", tmp_path / "huge.txt"
        with open(big_bin, "wb") as fw:
            fw.truncate(ub._MAX_BIN_FILE_SIZE + 1)

        assert ub._convert_ub_ubmem_daw(str(big_bin), str(txt)) is False
        assert ub._convert_ub_ubtpl_acl_src(str(big_bin), str(txt)) is False
        assert "Parse error: ubmem_daw" in caplog.text
        assert "Parse error: ubtpl_acl_src" in caplog.text
        assert not txt.exists()

        miss_txt = tmp_path / "miss.txt"
        assert (
            ub._convert_ub_ubmem_daw(str(tmp_path / "no.bin"), str(miss_txt)) is False
        )
        assert "not found" in caplog.text and not miss_txt.exists()

    def test_atomic_write_permissions_and_failure_cleanup(
        self, tmp_path, monkeypatch, caplog
    ):
        bin_path, txt_path = tmp_path / "daw.bin", tmp_path / "daw.txt"
        bin_path.write_bytes(struct.pack("4B", 1, 1, 2, 0))
        prev_umask = os.umask(0o002)
        try:
            assert ub._convert_ub_ubmem_daw(str(bin_path), str(txt_path)) is True
            assert stat.S_IMODE(txt_path.stat().st_mode) == 0o664
            os.umask(0o022)
            txt_022 = tmp_path / "daw_022.txt"
            assert ub._convert_ub_ubmem_daw(str(bin_path), str(txt_022)) is True
            assert stat.S_IMODE(txt_022.stat().st_mode) == 0o644
            os.chmod(str(txt_path), 0o640)
            assert ub._convert_ub_ubmem_daw(str(bin_path), str(txt_path)) is True
            assert stat.S_IMODE(txt_path.stat().st_mode) == 0o640
        finally:
            os.umask(prev_umask)
        txt_path.write_text("existing-valid-content", encoding="utf-8")
        monkeypatch.setattr(ub.os, "replace", _raise_os_error)
        assert ub._convert_ub_ubmem_daw(str(bin_path), str(txt_path)) is False
        assert "Unexpected error: ubmem_daw" in caplog.text
        assert txt_path.read_text(encoding="utf-8") == "existing-valid-content"
        assert list(tmp_path.glob("*.tmp")) == []
        monkeypatch.setattr(ub.os, "fdopen", _raise_os_error)
        new_txt = tmp_path / "fresh.txt"
        assert ub._convert_ub_ubmem_daw(str(bin_path), str(new_txt)) is False
        assert not new_txt.exists() and list(tmp_path.glob("*.tmp")) == []

    def test_converter_map_dispatch_and_internal_name_rejection(self, tmp_path):
        for name in ub.ub_file_names:
            assert name in ub._CONVERTER_MAP
        assert "port_status" in ub._CONVERTER_MAP
        assert "port_perf_test" in ub._CONVERTER_MAP

        ok, txt = _exec(tmp_path, "file", b"1234", ub._convert_ub_file, "file")
        assert ok is False and not txt.exists()

    def test_convert_ub_files_and_in_place_remove_failure(self, tmp_path, monkeypatch):
        bin_dir, txt_dir = tmp_path / "bins", tmp_path / "txts"
        bin_dir.mkdir()
        txt_dir.mkdir()
        payloads = {
            "ubnl_dfx_statistic": _pack_ubnl_dfx(1),
            "ubnl_dfx_ssu_schedule": _pack_ubnl_dfx(1),
            "ubnl_dfx_config_item": _pack_ubnl_dfx(1),
            "ubmem_daw": struct.pack("4B", 1, 2, 3, 4),
            "ubtpl_acl_src": _pack_ubtpl_acl([]),
            "sl_to_vl": _pack_sl_to_vl(),
        }
        for name, data in payloads.items():
            (bin_dir / f"{name}.bin").write_bytes(data)

        ub.convert_ub_files(str(bin_dir), str(txt_dir))
        for name in ub.ub_file_names:
            assert (txt_dir / f"{name}.txt").is_file()

        monkeypatch.setattr(ub.os, "remove", _raise_os_error)
        assert ub.parse_ub_in_place(str(bin_dir)) is False
        assert os.path.isfile(str(bin_dir / "ubmem_daw.txt"))
