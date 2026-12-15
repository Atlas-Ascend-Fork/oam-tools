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

import inspect
import logging
import os

import pytest

from collect.ops import ops_collect

_ENV_KEYS = (
    "ASCEND_OPP_PATH",
    "ASCEND_CACHE_PATH",
    "ASCEND_WORK_PATH",
    "NPU_COLLECT_PATH",
    "ASCEND_CUSTOM_OPP_PATH",
    "ASCEND_PROCESS_LOG_PATH",
)


@pytest.fixture
def env_sandbox(tmp_path, monkeypatch):
    home, work = tmp_path / "home", tmp_path / "work"
    home.mkdir()
    work.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    orig = ops_collect.ParamDict.get_arg
    monkeypatch.setattr(
        ops_collect.ParamDict,
        "get_arg",
        lambda self, name: None if name == "task_dir" else orig(self, name),
    )
    for key in _ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(work)
    return tmp_path


def _write_op(directory, stem, text, obj_bytes=b"ELF"):
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / (stem + ".json")
    json_path.write_text(text, encoding="utf-8")
    obj_path = directory / (stem + ".o")
    if obj_bytes is not None:
        obj_path.write_bytes(obj_bytes)
    return json_path, obj_path


def _write_plog(output_root, lines, subdir="run"):
    plog = output_root / "dfx" / "log" / "host" / "cann" / subdir / "plog" / "p.log"
    plog.parent.mkdir(parents=True, exist_ok=True)
    plog.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _fault_line(kernel, prefix="Aicore kernel execute failed", ext=None):
    extra = f", fault kernel info ext={ext}" if ext is not None else ""
    return f"{prefix}, stream_id=1, task_id=1, fault kernel_name={kernel}{extra}, id=1"


def test_is_same_or_subpath_guards_prefix_collision_and_value_error(mocker):
    assert ops_collect._is_same_or_subpath("/a/b", "/a/b") is True
    assert ops_collect._is_same_or_subpath("/a/b/c", "/a/b") is True
    assert ops_collect._is_same_or_subpath("/a/b_extra", "/a/b") is False
    assert ops_collect._is_same_or_subpath("/a", "/a/b") is False
    assert ops_collect._is_same_or_subpath("", "/a/b") is False
    mocker.patch("os.path.commonpath", side_effect=ValueError("cross drive"))
    assert ops_collect._is_same_or_subpath("/a/b", "/a") is False


def test_dedupe_search_roots_normalizes_parents_splits_and_excludes_output(tmp_path):
    parent, sibling, out_dir = tmp_path / "p", tmp_path / "out_extra", tmp_path / "out"
    child, opp = parent / "c", tmp_path / "opp"
    opp_kernel, opp_other = opp / "built-in" / "kernel", opp / "other"
    for path in (child, sibling, out_dir, opp_kernel, opp_other):
        path.mkdir(parents=True)
    link = tmp_path / "p_link"
    link.symlink_to(parent)
    opp_norms = frozenset([ops_collect._normalize_path(str(opp))])
    excluded = [ops_collect._normalize_path(str(out_dir))]
    raw = [
        str(out_dir),
        os.pathsep.join([str(parent), str(child), str(link)]),
        str(sibling),
        str(opp),
        str(opp_kernel),
        str(opp_other),
    ]
    assert ops_collect._dedupe_search_roots(raw, excluded, opp_norms) == [
        str(parent),
        str(sibling),
        str(opp),
        str(opp_other),
    ]


def test_higher_priority_child_kept_and_pruned_during_parent_scan(
    env_sandbox, monkeypatch, mocker
):
    work = env_sandbox / "work"
    cache_json, _ = _write_op(work / "cache", "noise", '{"kernelName": "NoiseOp"}')
    _write_op(work / "other", "target", '{"kernelName": "TargetOp"}', b"from_other")
    monkeypatch.setenv("ASCEND_CACHE_PATH", str(work / "cache"))
    monkeypatch.setenv("ASCEND_WORK_PATH", str(work))
    output_root, ops_out = env_sandbox / "out", env_sandbox / "out" / "dfx" / "ops"
    _write_plog(output_root, [_fault_line("TargetOp")])

    spy = mocker.spy(ops_collect, "_read_json_text")
    assert ops_collect.collect_ops_files_env_var(str(output_root), str(ops_out)) is True
    reads = [os.path.realpath(c.args[0]) for c in spy.call_args_list]
    assert reads.count(os.path.realpath(str(cache_json))) == 1
    assert (ops_out / "target.o").read_bytes() == b"from_other"


def test_output_dir_pruned_in_place_during_env_var_scan(
    env_sandbox, monkeypatch, mocker
):
    work = env_sandbox / "work"
    output_root = work / "asys_out"
    ops_out = output_root / "dfx" / "ops"
    unrelated_json, _ = _write_op(work / "other", "other", '{"kernelName": "OtherOp"}')
    _write_op(ops_out, "self_op", '{"kernelName": "SelfOnlyKernel"}', b"stale")
    _write_plog(output_root, [_fault_line("SelfOnlyKernel")])
    monkeypatch.setenv("ASCEND_WORK_PATH", str(work))
    spy = mocker.spy(ops_collect, "_read_json_text")
    assert (
        ops_collect.collect_ops_files_env_var(str(output_root), str(ops_out)) is False
    )
    reads = [os.path.realpath(c.args[0]) for c in spy.call_args_list]
    assert reads == [os.path.realpath(str(unrelated_json))]


def test_current_path_under_opp_root_collects_non_kernel_ops(env_sandbox, monkeypatch):
    opp = env_sandbox / "opp"
    cwd_under_opp = opp / "workspace"
    _write_op(cwd_under_opp / "custom", "target", '{"kernelName": "OppSubOp"}', b"elf")
    monkeypatch.setenv("ASCEND_OPP_PATH", str(opp))
    monkeypatch.chdir(cwd_under_opp)
    output_root, ops_out = env_sandbox / "out", env_sandbox / "out" / "dfx" / "ops"
    _write_plog(output_root, [_fault_line("OppSubOp")])

    assert ops_collect.collect_ops_files_env_var(str(output_root), str(ops_out)) is True
    assert (ops_out / "target.json").is_file()
    assert (ops_out / "target.o").read_bytes() == b"elf"


def test_opp_path_prunes_non_kernel_and_vcs_dirs_and_supports_pathsep(
    env_sandbox, monkeypatch, mocker
):
    opp1, opp2 = env_sandbox / "opp1", env_sandbox / "opp2"
    pruned = [
        _write_op(opp1 / d, "fake", '{"kernelName": "OppTarget"}')[0]
        for d in ("config", "debug_kernel", "op_proto", ".git", "__pycache__")
    ]
    _write_op(
        opp2 / "built-in" / "kernel", "real", '{"kernelName": "OppTarget"}', b"opp2"
    )
    monkeypatch.setenv("ASCEND_OPP_PATH", os.pathsep.join([str(opp1), str(opp2)]))
    output_root, ops_out = env_sandbox / "out", env_sandbox / "out" / "dfx" / "ops"
    _write_plog(output_root, [_fault_line("OppTarget")])

    spy = mocker.spy(ops_collect, "_read_json_text")
    assert ops_collect.collect_ops_files_env_var(str(output_root), str(ops_out)) is True
    seen = {os.path.realpath(c.args[0]) for c in spy.call_args_list}
    assert not any(os.path.realpath(str(p)) in seen for p in pruned)
    assert (ops_out / "real.o").read_bytes() == b"opp2"


def test_json_prefilter_skips_deserialization_for_unrelated_files(tmp_path, mocker):
    for idx in range(25):
        _write_op(tmp_path, f"other_{idx}", f'{{"kernelName": "Other_{idx}"}}', None)
    _write_op(
        tmp_path, "false_hit", '{"kernelName": "Other", "desc": "FastFilter"}', None
    )
    hit_json, hit_o = _write_op(tmp_path, "hit", '{"kernelName": "FastFilter"}', b"ok")
    spy = mocker.spy(ops_collect.json, "loads")
    found = ops_collect.get_fault_kernel_name_files(str(tmp_path), "FastFilter")
    assert spy.call_count == 2
    assert found == [str(hit_json), str(hit_o)]


@pytest.mark.parametrize(
    "raw_bytes,expected",
    [
        (
            b'{"binFileName": "B1", "kernelName": "K1", "kernelList": null}',
            ["B1", "K1"],
        ),
        (b'{"kernelName": "K1", "kernelList": "bad"}', ["K1"]),
        (
            b'{"kernelList": [null, "bad", 42, {}, {"other": 1}, '
            b'{"kernelName": null}, {"kernelName": ""}, {"kernelName": "K2"}]}',
            ["K2"],
        ),
        (b"[]", []),
        (b"{broken", []),
        (b'{"kernelName": "K_utf8", "note": "\xff\xfe"}', ["K_utf8"]),
    ],
)
def test_get_all_kernel_name_from_file_handles_malformed_inputs(
    tmp_path, raw_bytes, expected
):
    sample = tmp_path / "sample.json"
    sample.write_bytes(raw_bytes)
    assert ops_collect.get_all_kernel_name_from_file(str(sample)) == expected
    assert ops_collect.get_all_kernel_name_from_file(str(tmp_path / "none.json")) == []


def test_get_fault_kernel_names_scans_all_lines_and_dedupes_in_order(tmp_path):
    output_root = tmp_path / "out"
    _write_plog(
        output_root,
        [
            "Aicore kernel execute failed, device_id=0",
            _fault_line("none"),
            _fault_line("KernelA_mix_aic"),
            _fault_line("KernelA_mix_aiv"),
            _fault_line("00_B", prefix="fftsplus task execute failed", ext="none"),
            _fault_line("00_C", ext="te_c_0"),
        ],
        subdir="run",
    )
    _write_plog(
        output_root, [_fault_line("KernelA"), _fault_line("KernelD")], subdir="debug"
    )
    assert ops_collect.get_fault_kernel_names(str(output_root)) == [
        "KernelA",
        "00_B",
        "te_c_0",
        "KernelD",
    ]
    assert ops_collect.get_fault_kernel_name(str(output_root)) == "KernelA"


def test_collect_ops_files_env_var_collects_multiple_kernels_across_roots(
    env_sandbox, monkeypatch, caplog
):
    cache, work = env_sandbox / "cache", env_sandbox / "work"
    _write_op(cache, "op_a", '{"kernelName": "KernelA"}', b"cache_a")
    _write_op(work, "op_a", '{"kernelName": "KernelA"}', b"work_a")
    _write_op(work, "op_b", '{"kernelName": "KernelB"}', b"work_b")
    monkeypatch.setenv("ASCEND_CACHE_PATH", str(cache))
    monkeypatch.setenv("ASCEND_WORK_PATH", str(work))
    output_root, ops_out = env_sandbox / "out", env_sandbox / "out" / "dfx" / "ops"
    _write_plog(
        output_root,
        [_fault_line("KernelA"), _fault_line("KernelB"), _fault_line("KernelMissing")],
    )
    with caplog.at_level(logging.WARNING):
        assert ops_collect.collect_ops_files_env_var(str(output_root), str(ops_out))
    assert (ops_out / "op_a.o").read_bytes() == b"cache_a"
    assert (ops_out / "op_b.o").read_bytes() == b"work_b"
    assert "KernelMissing" in caplog.text


def test_json_to_o_suffix_preserves_dot_json_in_parent_dir_and_stem(tmp_path):
    op_dir = tmp_path / "ops.json.cache" / "kernel"
    json_path, obj_path = _write_op(
        op_dir, "op.json.v1", '{"kernelName": "DotJsonKernel"}', b"real_obj"
    )
    (op_dir / "op.o.v1.o").write_bytes(b"decoy")
    found = ops_collect.get_fault_kernel_name_files(str(tmp_path), "DotJsonKernel")
    assert found == [str(json_path), str(obj_path)]


def test_legacy_contract_signature_non_str_and_empty_state(env_sandbox, mocker, caplog):
    assert (
        len(inspect.signature(ops_collect.get_fault_kernel_name_files).parameters) == 2
    )
    assert isinstance(ops_collect.GREP, str) and callable(ops_collect._grep_lines)
    assert ops_collect.get_fault_kernel_name_files(str(env_sandbox), True) == []
    assert ops_collect.get_fault_kernel_name_files(str(env_sandbox), None) == []

    walk_spy = mocker.patch("os.walk")
    out = env_sandbox / "empty_out"
    with caplog.at_level(logging.INFO):
        assert ops_collect.collect_ops_files_env_var(str(out), str(out / "ops")) is True
    walk_spy.assert_not_called()
    assert (
        "No fault operator file to collect, this is normal when no fault occurred."
        in caplog.text
    )
