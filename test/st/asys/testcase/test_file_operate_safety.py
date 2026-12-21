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

import errno
import logging
import os
import resource
from contextlib import contextmanager

import pytest

from common import file_operate
from common.file_operate import COPY_MODE, MOVE_MODE, FileOperate


def test_collect_tree_merges_logs_without_following_links(tmp_path, caplog):
    caplog.set_level(logging.WARNING)
    src, dst = tmp_path / "logs", tmp_path / "logs_archive"
    (src / "host").mkdir(parents=True)
    (dst / "host").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_bytes(b"original")
    (dst / "host" / "old").write_bytes(b"previous")
    (dst / "host" / "current").symlink_to(outside)
    (src / "host" / "current").write_bytes(b"new")
    (src / "latest").symlink_to("host/current")
    os.mkfifo(src / "events")

    assert FileOperate.collect_dir(src, dst, COPY_MODE)
    assert (dst / "host" / "old").read_bytes() == b"previous"
    assert (dst / "host" / "current").read_bytes() == b"new"
    assert not (dst / "host" / "current").is_symlink()
    assert outside.read_bytes() == b"original"
    assert os.readlink(dst / "latest") == "host/current"
    assert not os.path.lexists(dst / "events")
    assert "Skip special file (FIFO)" in caplog.text


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_collect_file_replaces_link_and_preserves_external_data(tmp_path, mode):
    src, dst = tmp_path / "trace", tmp_path / "archive"
    src.write_bytes(b"trace data")
    dst.mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"private")
    target = dst / src.name
    target.symlink_to(outside)

    assert FileOperate.collect_file_to_dir(str(src), str(dst), mode)
    assert src.exists() == (mode == COPY_MODE)
    assert not target.is_symlink()
    assert target.read_bytes() == b"trace data"
    assert outside.read_bytes() == b"private"


def test_move_tree_rejects_overlapping_paths_before_removal(tmp_path, caplog):
    src = tmp_path / "parent" / "logs"
    src.mkdir(parents=True)
    alias = tmp_path / "alias"
    alias.symlink_to(src)
    (src / "keep").write_bytes(b"logs")

    for target in (alias, alias / "child", src.parent):
        caplog.clear()
        assert not FileOperate.collect_dir(src, target, MOVE_MODE)
        assert str(src.resolve()) in caplog.text
        assert str(target.resolve()) in caplog.text
        assert (src / "keep").read_bytes() == b"logs"
    assert alias.is_symlink()
    assert not (src / "child").exists()


@pytest.mark.parametrize("link", [True, False])
def test_move_tree_replaces_only_the_destination(tmp_path, link):
    src, dst = tmp_path / "logs", tmp_path / "archive"
    src.mkdir()
    (src / "trace").write_bytes(b"new")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep").write_bytes(b"original")
    if link:
        dst.symlink_to(outside)
    else:
        dst.mkdir()
        (dst / "obsolete").touch()

    assert FileOperate.collect_dir(str(src), str(dst), MOVE_MODE)
    assert not src.exists()
    assert not dst.is_symlink()
    assert (dst / "trace").read_bytes() == b"new"
    assert not (dst / "obsolete").exists()
    assert (outside / "keep").read_bytes() == b"original"


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_collect_reports_blocked_destination(tmp_path, mode, caplog):
    src, blocker = tmp_path / "logs", tmp_path / "blocker"
    src.mkdir()
    trace = src / "trace"
    trace.write_bytes(b"keep")
    blocker.write_bytes(b"occupied")
    dst = blocker / "output"

    assert not FileOperate.collect_dir(str(src), str(dst), mode)
    assert str(src) in caplog.text and str(dst) in caplog.text
    caplog.clear()
    assert not FileOperate.collect_file_to_dir(str(trace), str(dst), mode)
    assert str(trace) in caplog.text and str(dst) in caplog.text
    assert trace.read_bytes() == b"keep"
    assert blocker.read_bytes() == b"occupied"


def test_cleanup_rejects_wrong_types_and_removes_dangling_links(tmp_path):
    logs, alias = tmp_path / "logs", tmp_path / "alias"
    logs.mkdir()
    alias.symlink_to(logs)
    assert not FileOperate.remove_file(logs)
    assert not FileOperate.remove_dir(alias)
    assert logs.is_dir()
    assert FileOperate.remove_dir(logs)
    assert alias.is_symlink()
    assert FileOperate.remove_file(alias)
    assert not os.path.lexists(alias)
    assert not FileOperate.remove_file(alias)
    assert not FileOperate.remove_dir(logs)


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_empty_destination_leaves_collected_log_intact(tmp_path, mode):
    logs = tmp_path / "logs"
    trace = logs / "trace"
    assert FileOperate.write_file(trace, "start")
    assert FileOperate.append_write_file(trace, "end")
    assert FileOperate.check_valid_dir(logs)
    assert not FileOperate.collect_file_to_dir(trace, "", mode)
    assert not FileOperate.collect_dir(logs, "", mode)
    assert trace.read_bytes() == b"startend"
    FileOperate.delete_dirs([logs])
    assert not logs.exists()


def test_write_to_directory_reports_the_path_and_keeps_contents(tmp_path, caplog):
    trace = tmp_path / "trace"
    trace.write_bytes(b"keep")
    assert not FileOperate.write_file(tmp_path, "replace")
    assert str(tmp_path) in caplog.text
    assert trace.read_bytes() == b"keep"


def test_collect_dir_copy_replaces_symlink_target_root_safely(tmp_path):
    src, external, dst_link = tmp_path / "src", tmp_path / "ext", tmp_path / "dst_link"
    src.mkdir()
    external.mkdir()
    (src / "log.txt").write_bytes(b"new")
    (external / "log.txt").write_bytes(b"orig")
    dst_link.symlink_to(external)
    assert FileOperate.collect_dir(src, dst_link, COPY_MODE)
    assert not dst_link.is_symlink() and (dst_link / "log.txt").read_bytes() == b"new"
    assert (external / "log.txt").read_bytes() == b"orig"


@pytest.mark.parametrize(
    "write", [FileOperate.write_file, FileOperate.append_write_file]
)
def test_write_preserves_log_behind_file_and_directory_links(tmp_path, write):
    external, archive = tmp_path / "external", tmp_path / "archive"
    external.mkdir()
    archive.symlink_to(external)
    log = external / "trace"
    log.write_bytes(b"original")
    alias = tmp_path / "alias"
    alias.symlink_to(log)

    for path in (alias, archive / "trace"):
        assert write(path, "changed") is False
        assert log.read_bytes() == b"original"
    assert alias.is_symlink() and archive.is_symlink()


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_collect_rejects_linked_output_directories(tmp_path, mode):
    src, external = tmp_path / "logs", tmp_path / "external"
    src.mkdir()
    (src / "trace").write_bytes(b"new")
    (external / "old").mkdir(parents=True)
    (external / "old" / "keep").write_bytes(b"original")
    archive = tmp_path / "archive"
    archive.symlink_to(external)

    for target in (archive, archive / "old"):
        assert FileOperate.collect_file_to_dir(src / "trace", target, mode) is False
    assert FileOperate.collect_dir(src, archive / "old", mode) is False
    assert (src / "trace").read_bytes() == b"new"
    assert (external / "old" / "keep").read_bytes() == b"original"
    assert not list(external.rglob("trace"))


def test_collect_copy_to_parent_preserves_source_on_name_collision(tmp_path):
    src = tmp_path / "parent" / "src"
    src.mkdir(parents=True)
    (src / "src").write_bytes(b"data")
    (src / "keep").write_bytes(b"original")

    assert FileOperate.collect_dir(src, src.parent, COPY_MODE) is False
    assert (src / "keep").read_bytes() == b"original"
    assert not (src.parent / "keep").exists()


def test_move_and_cleanup_preserve_link_with_trailing_slash(tmp_path):
    src, archive, external = tmp_path / "logs", tmp_path / "archive", tmp_path / "ext"
    src.mkdir()
    (src / "trace").write_bytes(b"source")
    external.mkdir()
    (external / "keep").write_bytes(b"original")
    archive.symlink_to(external)
    path = str(archive) + os.sep

    assert FileOperate.collect_dir(src, path, MOVE_MODE) is False
    assert FileOperate.remove_dir(path) is False
    assert (src / "trace").read_bytes() == b"source"
    assert archive.is_symlink()
    assert (external / "keep").read_bytes() == b"original"


@pytest.mark.parametrize("as_link", [False, True])
def test_merge_preserves_previously_collected_directory(tmp_path, as_link, caplog):
    src, dst = tmp_path / "logs", tmp_path / "archive"
    src.mkdir()
    saved = dst / "conflict" / "nested" / "collected.log"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(b"archived")
    (src / "current.log").write_bytes(b"current")
    if as_link:
        (src / "conflict").symlink_to("current.log")
    else:
        (src / "conflict").write_bytes(b"replacement")

    assert FileOperate.copy_dir(src, dst) is False
    assert str(dst / "conflict") in caplog.text
    assert saved.read_bytes() == b"archived"
    assert (dst / "current.log").read_bytes() == b"current"


def _open_fds():
    for path in ("/proc/self/fd", "/dev/fd"):
        if os.path.isdir(path):
            return set(os.listdir(path))
    raise OSError("No file descriptor directory available")


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_nested_collection_releases_fds_on_success_and_blocked_link(tmp_path, mode):
    source = tmp_path / "source"
    source.mkdir()
    (source / "trace").write_bytes(b"original")
    archive = tmp_path / "archive" / "host"
    external = tmp_path / "external"
    external.mkdir()
    before = _open_fds()
    assert FileOperate.write_file(archive / "log", "start")
    assert FileOperate.append_write_file(archive / "log", "end")
    (archive / "linked").symlink_to(external)
    blocked = archive / "linked" / "missing"
    assert not FileOperate.write_file(blocked / "trace", "bad")
    assert not FileOperate.collect_file_to_dir(source / "trace", blocked, mode)
    assert not FileOperate.collect_dir(source, blocked / "dir", mode)
    assert not list(external.iterdir())
    assert FileOperate.collect_dir(source, archive / "new" / "tree", mode)
    assert (archive / "log").read_bytes() == b"startend"
    assert (archive / "new" / "tree" / "trace").read_bytes() == b"original"
    assert _open_fds() == before


def test_merge_collects_nested_errors_without_leaking_descriptors(tmp_path, caplog):
    source, target = tmp_path / "logs", tmp_path / "output"
    (source / "host").mkdir(parents=True)
    (source / "host" / "collision").write_bytes(b"new")
    (target / "host" / "collision").mkdir(parents=True)
    (source / "ok").write_bytes(b"other")
    before = _open_fds()
    assert not FileOperate.copy_dir(source, target)
    assert _open_fds() == before
    assert (target / "host" / "collision").is_dir()
    assert (target / "ok").read_bytes() == b"other"
    assert str(target / "host" / "collision") in caplog.text


def test_create_nested_directory_rejects_link_and_releases_fds(tmp_path):
    outside = tmp_path / "external"
    outside.mkdir()
    root = tmp_path / "archive"
    before = _open_fds()
    assert FileOperate.create_dir(root / "nested")
    assert FileOperate.create_dir(root / "nested", exist_ok=True)
    assert not FileOperate.create_dir(root / "nested")
    (root / "alias").symlink_to(outside)
    assert not FileOperate.create_dir(root / "alias" / "child")
    assert not FileOperate.create_dir(root / "alias", exist_ok=True)
    assert not list(outside.iterdir())
    assert _open_fds() == before


def test_file_transfer_rejects_self_and_move_collision(tmp_path):
    source = tmp_path / "trace"
    source.write_bytes(b"new")
    archive = tmp_path / "archive"
    archive.mkdir()
    (archive / "trace").write_bytes(b"previous")
    assert not FileOperate.copy_file_to_dir(source, tmp_path)
    assert not FileOperate.move_file_to_dir(source, archive)
    assert source.read_bytes() == b"new"
    assert (archive / "trace").read_bytes() == b"previous"
    assert FileOperate.copy_file_to_dir(source, archive)
    assert (archive / "trace").read_bytes() == b"new"


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_directory_transfer_stays_in_open_parent_after_swap(
    tmp_path, mode, monkeypatch
):
    src = tmp_path / "logs"
    src.mkdir()
    (src / "trace").write_bytes(b"new")
    parent, opened = tmp_path / "archive", tmp_path / "opened"
    external = tmp_path / "external"
    (external / "host" / "output").mkdir(parents=True)
    (external / "host" / "output" / "trace").write_bytes(b"keep")
    real_mkdir = os.mkdir

    def swap_parent(name, *args, **kwargs):
        real_mkdir(name, *args, **kwargs)
        if name == "host":
            assert kwargs["dir_fd"] is not None
            parent.rename(opened)
            parent.symlink_to(external)

    before = _open_fds()
    monkeypatch.setattr(os, "mkdir", swap_parent)
    assert FileOperate.collect_dir(src, parent / "host" / "output", mode)
    assert parent.is_symlink()
    assert (opened / "host" / "output" / "trace").read_bytes() == b"new"
    assert (external / "host" / "output" / "trace").read_bytes() == b"keep"
    assert _open_fds() == before


def test_copy_dir_rejects_existing_file_target_and_keeps_content(tmp_path, caplog):
    src = tmp_path / "source"
    (src / "nested").mkdir(parents=True)
    (src / "nested" / "trace.log").write_bytes(b"new")
    (src / "sibling.log").write_bytes(b"ok")

    root_file = tmp_path / "existing_root"
    root_file.write_bytes(b"keep-root")
    before = _open_fds()
    caplog.clear()
    assert FileOperate.copy_dir(src, root_file) is False
    assert _open_fds() == before
    assert root_file.is_file()
    assert root_file.read_bytes() == b"keep-root"
    assert str(root_file) in caplog.text
    assert "Cannot replace a file with a directory" in caplog.text

    dst = tmp_path / "archive"
    dst.mkdir()
    (dst / "nested").write_bytes(b"keep-nested")
    caplog.clear()
    assert FileOperate.copy_dir(src, dst) is False
    assert _open_fds() == before
    assert (dst / "nested").is_file()
    assert (dst / "nested").read_bytes() == b"keep-nested"
    assert (dst / "sibling.log").read_bytes() == b"ok"
    assert str(dst / "nested") in caplog.text
    assert "Cannot replace a file with a directory" in caplog.text


@pytest.mark.parametrize("mode", [0o300, 0o330])
def test_non_readable_target_dir_end_to_end_operations(tmp_path, mode):
    target_dir = tmp_path / f"wx_{oct(mode)}"
    target_dir.mkdir()
    src_file = tmp_path / "trace.log"
    src_file.write_bytes(b"payload")
    src_dir = tmp_path / "bundle"
    src_dir.mkdir()
    (src_dir / "event.log").write_bytes(b"event")
    before = _open_fds()
    os.chmod(str(target_dir), mode)
    try:
        plain = target_dir / "baseline.txt"
        with open(plain, "w", encoding="utf-8") as handle:
            handle.write("ok")
        assert plain.read_text(encoding="utf-8") == "ok"
        assert FileOperate.write_file(target_dir / "out.txt", "a") is True
        assert FileOperate.append_write_file(target_dir / "out.txt", "b") is True
        assert FileOperate.create_dir(target_dir / "sub") is True
        assert FileOperate.copy_file_to_dir(src_file, target_dir) is True
        assert FileOperate.copy_dir(src_dir, target_dir / "copied") is True
        assert (target_dir / "out.txt").read_text(encoding="utf-8") == "ab"
        assert (target_dir / "trace.log").read_bytes() == b"payload"
        assert (target_dir / "copied" / "event.log").read_bytes() == b"event"
        assert FileOperate.remove_dir(target_dir / "sub") is True
    finally:
        os.chmod(str(target_dir), 0o700)
    assert _open_fds() == before


@pytest.mark.parametrize("mode", [COPY_MODE, MOVE_MODE])
def test_bind_mount_same_inode_and_source_swap_preserve_target(
    tmp_path, mode, monkeypatch
):
    src, dst = tmp_path / "source", tmp_path / "target"
    src.mkdir()
    dst.mkdir()
    (src / "data.log").write_bytes(b"src-data")
    (dst / "keep.log").write_bytes(b"dst-keep")
    real_stat = os.stat
    shared = real_stat(src)
    before = _open_fds()

    def aliased_stat(path, *args, **kwargs):
        if kwargs.get("dir_fd") is None and os.fsdecode(path) == str(dst):
            return shared
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", aliased_stat)
    assert FileOperate.collect_dir(src, dst, mode) is False
    assert (dst / "keep.log").read_bytes() == b"dst-keep"
    assert (src / "data.log").read_bytes() == b"src-data"
    assert _open_fds() == before


def test_cross_device_move_dir_keeps_existing_target_when_source_has_fifo(
    tmp_path, mocker
):
    src, dst = tmp_path / "source", tmp_path / "target"
    src.mkdir()
    dst.mkdir()
    os.mkfifo(src / "pipe.fifo")
    (src / "trace.log").write_bytes(b"new-trace")
    (dst / "keep.log").write_bytes(b"keep-existing")
    before = _open_fds()
    mocker.patch("os.rename", side_effect=OSError(errno.EXDEV, "Cross-device link"))

    assert FileOperate.move_dir(src, dst) is False
    assert _open_fds() == before
    assert (dst / "keep.log").read_bytes() == b"keep-existing"
    assert not (dst / "trace.log").exists()
    assert (src / "trace.log").read_bytes() == b"new-trace"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["source", "target"]

    os.unlink(src / "pipe.fifo")
    assert FileOperate.move_dir(src, dst) is True
    assert _open_fds() == before
    assert not src.exists()
    assert (dst / "trace.log").read_bytes() == b"new-trace"
    assert not (dst / "keep.log").exists()


def test_source_swapped_to_target_race_preserves_target_end_to_end(
    tmp_path, monkeypatch
):
    src, dst = tmp_path / "source", tmp_path / "target"
    parked = tmp_path / "parked"
    src.mkdir()
    dst.mkdir()
    (src / "item.log").write_bytes(b"src-item")
    (dst / "item.log").write_bytes(b"dst-keep")
    before = _open_fds()
    real_check = file_operate._check_move_target

    def swap_after_pin(*args, **kwargs):
        res = real_check(*args, **kwargs)
        src.rename(parked)
        src.symlink_to(dst)
        return res

    monkeypatch.setattr(file_operate, "_check_move_target", swap_after_pin)
    assert FileOperate.move_dir(src, dst) is False
    assert _open_fds() == before
    assert (dst / "item.log").read_bytes() == b"dst-keep"
    assert (parked / "item.log").read_bytes() == b"src-item"


@contextmanager
def _ensure_nofile_limit(needed):
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft >= needed:
        yield
        return
    if hard != resource.RLIM_INFINITY and hard < needed:
        pytest.skip(f"RLIMIT_NOFILE hard limit {hard} < {needed}")
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (needed, hard))
    except (OSError, ValueError):
        pytest.skip(f"Cannot raise RLIMIT_NOFILE soft limit {soft} to {needed}")
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))


def test_move_dir_swap_failure_rollback_and_deep_remove_dir(tmp_path, mocker):
    src, dst = tmp_path / "source", tmp_path / "target"
    src.mkdir()
    dst.mkdir()
    (src / "payload.log").write_bytes(b"payload")
    (dst / "keep.log").write_bytes(b"keep")
    before = _open_fds()
    mocker.patch.object(
        file_operate,
        "_swap_staged_target",
        side_effect=OSError(errno.ENOTEMPTY, "Directory not empty"),
    )
    assert FileOperate.move_dir(src, dst) is False
    assert (src / "payload.log").read_bytes() == b"payload"
    assert (dst / "keep.log").read_bytes() == b"keep"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["source", "target"]

    depth = 1000
    with _ensure_nofile_limit(depth + 128):
        deep = tmp_path / "deep"
        deep.mkdir()
        cur = os.open(str(deep), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for _ in range(depth):
                os.mkdir("d", 0o750, dir_fd=cur)
                nxt = os.open(
                    "d", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=cur
                )
                os.close(cur)
                cur = nxt
        finally:
            os.close(cur)
        assert FileOperate.remove_dir(deep) is True
        assert not deep.exists()
    assert _open_fds() == before
