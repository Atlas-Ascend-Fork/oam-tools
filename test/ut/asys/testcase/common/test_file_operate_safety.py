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
import os
import resource
import shutil
import socket
import stat
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from common import FileOperate as f
from common import file_operate
from testcase.conftest import AssertTest


def _read(path):
    return path.read_text(encoding="utf-8")


def _write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _link(target, link_path):
    os.symlink(str(target), str(link_path))


def _make_pair(tmp_path, create_dst=False):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    if create_dst:
        dst.mkdir()
    return src, dst


def _mock_dir_checks(mocker, src_real, dst_real):
    mocker.patch("os.path.exists", return_value=True)
    mocker.patch("os.path.isdir", return_value=True)
    mocker.patch("os.access", return_value=True)
    return mocker.patch("os.path.realpath", side_effect=[src_real, dst_real])


def _create_unix_socket(directory, name, monkeypatch):
    prev_cwd = os.getcwd()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    os.chdir(str(directory))
    try:
        sock.bind(name)
    except PermissionError:
        # A sandbox may forbid bind. Supply the live socket's metadata for the entry.
        entry = directory / name
        entry.touch()
        real_stat = os.stat

        def socket_stat(path, *args, **kwargs):
            if path in (str(entry), name) and not kwargs.get("follow_symlinks", True):
                return os.fstat(sock.fileno())
            return real_stat(path, *args, **kwargs)

        monkeypatch.setattr(os, "stat", socket_stat)
    finally:
        os.chdir(prev_cwd)
    return sock


class TestSpecialFileSkipping(AssertTest):
    def test_copy_dir_skips_fifo_and_unix_socket(self, tmp_path, caplog, monkeypatch):
        src, dst = _make_pair(tmp_path)
        os.mkfifo(str(src / "event.fifo"))
        _write(src / "plain.txt", "ok")
        sock = _create_unix_socket(src, "ipc.sock", monkeypatch)
        try:
            caplog.clear()
            assert f.copy_dir(str(src), str(dst)) is True
        finally:
            sock.close()
        assert _read(dst / "plain.txt") == "ok"
        assert not os.path.lexists(str(dst / "event.fifo"))
        assert not os.path.lexists(str(dst / "ipc.sock"))
        assert "Skip special file (FIFO)" in caplog.text
        assert "Skip special file (socket)" in caplog.text
        assert caplog.text.isascii()

    @pytest.mark.parametrize(
        "mode_bits, expected_label",
        [
            (stat.S_IFSOCK, "socket"),
            (stat.S_IFBLK, "block device"),
            (stat.S_IFCHR, "character device"),
            (0o160000, "special file"),
        ],
    )
    def test_copy_dir_skips_special_modes(
        self, tmp_path, mocker, caplog, mode_bits, expected_label
    ):
        src, dst = _make_pair(tmp_path)
        node = src / "device_node"
        _write(node, "stub")
        _write(src / "plain.txt", "ok")
        real_stat = os.stat

        def fake_stat(path, *args, **kwargs):
            if (
                path == "device_node"
                and kwargs.get("dir_fd") is not None
                and not kwargs.get("follow_symlinks", True)
            ):
                return SimpleNamespace(st_mode=mode_bits | 0o600)
            return real_stat(path, *args, **kwargs)

        mocker.patch("os.stat", side_effect=fake_stat)
        caplog.clear()
        assert f.copy_dir(str(src), str(dst)) is True
        assert _read(dst / "plain.txt") == "ok"
        assert not os.path.lexists(str(dst / "device_node"))
        assert f"Skip special file ({expected_label})" in caplog.text

    def test_copy_dir_preserves_fifo_symlink_and_handles_lstat_error(
        self, tmp_path, mocker
    ):
        fifo, (src, dst) = tmp_path / "external.fifo", _make_pair(tmp_path)
        os.mkfifo(str(fifo))
        _link(fifo, src / "fifo_link")
        bad_file = src / "bad.txt"
        _write(bad_file, "bad")
        _write(src / "good.txt", "good")
        real_stat = os.stat

        def fake_stat(path, *args, **kwargs):
            if (
                path == "bad.txt"
                and kwargs.get("dir_fd") is not None
                and not kwargs.get("follow_symlinks", True)
            ):
                raise PermissionError(13, "Permission denied")
            return real_stat(path, *args, **kwargs)

        mocker.patch("os.stat", side_effect=fake_stat)
        assert f.copy_dir(str(src), str(dst)) is False
        assert os.path.islink(str(dst / "fifo_link"))
        assert os.readlink(str(dst / "fifo_link")) == str(fifo)
        assert _read(dst / "good.txt") == "good"


class TestTargetSymlinkOverwrite(AssertTest):
    def test_copy_dir_replaces_target_file_and_dir_symlinks_safely(self, tmp_path):
        outside_file, outside_dir = tmp_path / "outside.txt", tmp_path / "outside_dir"
        _write(outside_file, "keep")
        outside_dir.mkdir()
        src, dst = _make_pair(tmp_path, create_dst=True)
        _write(src / "item.txt", "updated")
        _write(src / "sub" / "child.txt", "inside")
        _link(outside_file, dst / "item.txt")
        _link(outside_dir, dst / "sub")
        assert f.copy_dir(str(src), str(dst)) is True
        assert not os.path.islink(str(dst / "item.txt"))
        assert _read(dst / "item.txt") == "updated"
        assert _read(outside_file) == "keep"
        assert not os.path.islink(str(dst / "sub"))
        assert _read(dst / "sub" / "child.txt") == "inside"
        assert not (outside_dir / "child.txt").exists()

    def test_copy_dir_replaces_dangling_self_and_conflicting_entries(self, tmp_path):
        src, dst = _make_pair(tmp_path, create_dst=True)
        _write(src / "dangling.txt", "fresh")
        _write(src / "self.txt", "origin")
        _write(src / "as_dir" / "new.txt", "dir_val")
        _write(src / "as_file", "file_val")
        _write(src / "ro.txt", "new_ro")
        new_link_dest = tmp_path / "new_dest"
        _link(new_link_dest, src / "link_entry")
        _link(tmp_path / "missing_a", dst / "dangling.txt")
        _link(src / "self.txt", dst / "self.txt")
        _link(tmp_path / "missing_b", dst / "link_entry")
        _write(dst / "as_file" / "old.txt", "old")
        _write(dst / "as_dir", "old_file")
        ro_target = dst / "ro.txt"
        _write(ro_target, "old_ro")
        os.chmod(str(ro_target), 0o400)
        assert f.copy_dir(str(src), str(dst)) is False
        assert _read(dst / "as_file" / "old.txt") == "old"
        assert _read(dst / "dangling.txt") == "fresh"
        assert _read(dst / "self.txt") == "origin"
        assert not os.path.islink(str(dst / "self.txt"))
        assert os.readlink(str(dst / "link_entry")) == str(new_link_dest)
        assert _read(dst / "as_dir") == "old_file"
        assert _read(dst / "ro.txt") == "new_ro"

    def test_copy_and_move_file_to_dir_handle_target_symlinks(self, tmp_path):
        outside = tmp_path / "outside.txt"
        _write(outside, "keep")
        src, dst = _make_pair(tmp_path, create_dst=True)
        _write(src / "a.txt", "copied")
        _write(src / "b.txt", "moved")
        _link(outside, dst / "a.txt")
        _link(tmp_path / "missing", dst / "b.txt")
        assert f.copy_file_to_dir(str(src / "a.txt"), str(dst)) is True
        assert not os.path.islink(str(dst / "a.txt"))
        assert _read(dst / "a.txt") == "copied"
        assert _read(outside) == "keep"
        assert f.move_file_to_dir(str(src / "b.txt"), str(dst)) is True
        assert _read(dst / "b.txt") == "moved"
        assert not (src / "b.txt").exists()
        same_link = src / "same_link.txt"
        _link(outside, same_link)
        assert f.copy_file_to_dir(str(same_link), str(src)) is False
        assert os.path.islink(str(same_link))


class TestPathContainmentAndCommonpath(AssertTest):
    @pytest.mark.parametrize(
        "src_real, dst_real, expected",
        [
            ("/", "/out/target", False),
            ("//", "/out/target", False),
            ("/", "/", False),
            ("/source/", "/source/child", False),
            ("/source", "/source_sibling", True),
            ("/source", "/source..", True),
        ],
    )
    def test_copy_dir_commonpath_and_realpath_call_count(
        self, mocker, src_real, dst_real, expected
    ):
        mocker.patch("common.file_operate._copytree_merge")
        realpath = _mock_dir_checks(mocker, src_real, dst_real)
        assert f.copy_dir("./src", "./dst") is expected
        assert realpath.call_count == 2

    def test_is_subpath_and_symlink_containment(self, tmp_path, mocker):
        assert file_operate._is_subpath("/", "/data/out") is True
        assert file_operate._is_subpath("/a/", "/a/b") is True
        assert file_operate._is_subpath("/a", "/a/b/../..") is False
        assert file_operate._is_subpath("rel/dir", "/abs/dir") is False
        assert file_operate._is_subpath("", "/abs/dir") is False
        src, nested = tmp_path / "src", tmp_path / "src" / "nested"
        nested.mkdir(parents=True)
        _write(src / "file.txt", "data")
        _link(nested, tmp_path / "out_link")
        assert f.copy_dir(str(src), str(tmp_path / "out_link")) is False
        assert not (nested / "file.txt").exists()
        mocker.patch("os.path.commonpath", side_effect=ValueError("cross drive"))
        assert file_operate._is_subpath("/a", "/b") is False


class TestMoveDirSelfDestruction(AssertTest):
    def test_move_dir_rejects_self_child_and_parent_targets(self, tmp_path, caplog):
        parent = tmp_path / "parent"
        src, child = parent / "src", parent / "src" / "child"
        _write(src / "keep.txt", "important")
        _write(child / "nested.txt", "nested")
        alias = tmp_path / "alias"
        _link(src, alias)
        caplog.clear()
        assert f.move_dir(str(src), str(src)) is False
        assert f.move_dir(str(src), str(alias)) is False
        assert "cannot be the same" in caplog.text
        caplog.clear()
        assert f.move_dir(str(src), str(child)) is False
        assert f.move_dir(str(src), str(src / "new_child")) is False
        assert "cannot be in the data directory" in caplog.text
        caplog.clear()
        assert f.move_dir(str(src), str(parent)) is False
        assert "cannot be in the target directory" in caplog.text
        assert _read(src / "keep.txt") == "important"
        assert _read(child / "nested.txt") == "nested"

    @pytest.mark.parametrize(
        "src_real, dst_real", [("/", "/data/out"), ("/data/src", "/")]
    )
    def test_move_dir_rejects_root_path_containment(self, mocker, src_real, dst_real):
        remove = mocker.patch.object(file_operate, "_remove_tree")
        move = mocker.patch("os.rename")
        _mock_dir_checks(mocker, src_real, dst_real)
        assert f.move_dir("./src", "./dst") is False
        remove.assert_not_called()
        move.assert_not_called()

    def test_move_dir_unlinks_target_symlinks_safely(self, tmp_path):
        outside, src, target_link = (
            tmp_path / "outside",
            tmp_path / "src",
            tmp_path / "dst_link",
        )
        _write(outside / "keep.txt", "intact")
        _write(src / "moved.txt", "ok")
        _link(outside, target_link)
        assert f.move_dir(str(src), str(target_link)) is True
        assert _read(outside / "keep.txt") == "intact"
        assert not os.path.islink(str(target_link))
        assert _read(target_link / "moved.txt") == "ok"
        src_two, dangling = tmp_path / "src_two", tmp_path / "dangling_target"
        _write(src_two / "data.txt", "two")
        _link(tmp_path / "missing", dangling)
        assert f.move_dir(str(src_two), str(dangling)) is True
        assert _read(dangling / "data.txt") == "two"


class TestErrorHandlingAndEnglishLogs(AssertTest):
    def test_copy_dir_flattens_nested_shutil_error_and_logs_ascii(
        self, tmp_path, mocker, caplog
    ):
        src, dst = _make_pair(tmp_path)
        _write(src / "sub" / "fail.txt", "x")
        _write(src / "sub" / "ok.txt", "y")
        copy_regular = file_operate._copy_regular

        def fail_nested(src_path, parent_fd, name, **kwargs):
            if os.path.basename(src_path) == "fail.txt":
                raise PermissionError(13, "Permission denied")
            copy_regular(src_path, parent_fd, name, **kwargs)

        mocker.patch.object(file_operate, "_copy_regular", side_effect=fail_nested)
        caplog.clear()
        assert f.copy_dir(str(src), str(dst)) is False
        assert _read(dst / "sub" / "ok.txt") == "y"
        assert "Copy directory" in caplog.text
        assert caplog.text.isascii()

    @pytest.mark.parametrize(
        "exc", [shutil.Error("move failed"), PermissionError(13, "Permission denied")]
    )
    def test_move_dir_catches_shutil_and_os_errors(self, tmp_path, mocker, caplog, exc):
        src, dst = _make_pair(tmp_path)
        mocker.patch("os.rename", side_effect=exc)
        caplog.clear()
        assert f.move_dir(str(src), str(dst)) is False
        assert "Move directory" in caplog.text
        assert caplog.text.isascii()

    def test_file_transfer_and_remove_methods_catch_errors(
        self, tmp_path, mocker, caplog
    ):
        src_file, dst_dir = tmp_path / "a.txt", tmp_path / "dst"
        _write(src_file, "a")
        _write(dst_dir / "a.txt", "existing")
        assert f.copy_file_to_dir(str(src_file), "") is False
        assert f.move_file_to_dir(str(src_file), None) is False
        assert f.copy_dir(str(dst_dir), "") is False
        assert f.move_dir(str(dst_dir), None) is False
        caplog.clear()
        assert f.move_file_to_dir(str(src_file), str(dst_dir)) is False
        assert "Move file" in caplog.text
        mocker.patch.object(
            file_operate, "_copy_regular", side_effect=shutil.SameFileError("same file")
        )
        assert f.copy_file_to_dir(str(src_file), str(dst_dir)) is False
        assert "Copy file" in caplog.text
        dir_link, dangling = tmp_path / "dir_link", tmp_path / "dangling"
        _link(dst_dir, dir_link)
        _link(tmp_path / "missing", dangling)
        assert f.remove_dir(str(dir_link)) is False
        assert "Remove directory" in caplog.text
        assert f.remove_file(str(dangling)) is True
        assert f.remove_file(str(dangling)) is False
        mocker.patch("os.unlink", side_effect=PermissionError(13, "Permission denied"))
        assert f.remove_file(str(src_file)) is False
        assert "Remove file" in caplog.text
        assert caplog.text.isascii()

    def test_copy_dir_unlinks_symlink_target_root_without_touching_external_dir(
        self, tmp_path
    ):
        src, external = tmp_path / "src", tmp_path / "external"
        _write(src / "a.txt", "from-src")
        _write(external / "a.txt", "keep-external")
        dst_link = tmp_path / "dst_link"
        _link(external, dst_link)
        assert f.copy_dir(str(src), str(dst_link) + os.sep) is True
        assert not os.path.islink(dst_link) and dst_link.is_dir()
        assert _read(dst_link / "a.txt") == "from-src"
        assert _read(external / "a.txt") == "keep-external"


@pytest.mark.parametrize("write", [f.write_file, f.append_write_file])
@pytest.mark.parametrize("link_is_parent", [False, True])
def test_write_rejects_symlink_before_creating_directories(
    tmp_path, write, link_is_parent, caplog
):
    outside, link = tmp_path / "outside", tmp_path / "alias"
    _write(outside / "log", "original")
    _link(outside if link_is_parent else outside / "log", link)
    path = link / "missing" / "log" if link_is_parent else link

    assert write(path, "new") is False
    assert str(path) in caplog.text
    assert link.is_symlink()
    assert _read(outside / "log") == "original"
    assert not (outside / "missing").exists()


@pytest.mark.parametrize("transfer", [f.copy_file_to_dir, f.move_file_to_dir])
@pytest.mark.parametrize("child", ["", "new/subdir"])
def test_file_transfer_rejects_linked_directory(tmp_path, transfer, child):
    src, outside = _make_pair(tmp_path, create_dst=True)
    _write(src / "log", "data")
    link = tmp_path / "alias"
    _link(outside, link)

    assert transfer(src / "log", str(link / child) + os.sep) is False
    assert _read(src / "log") == "data"
    assert link.is_symlink()
    assert not list(outside.iterdir())


@pytest.mark.parametrize("transfer", [f.copy_dir, f.move_dir])
def test_dir_transfer_rejects_symlink_ancestor(tmp_path, transfer, monkeypatch):
    monkeypatch.chdir(tmp_path)
    src, outside = _make_pair(tmp_path)
    _write(src / "log", "data")
    _write(outside / "sub" / "keep", "original")
    _link(outside, tmp_path / "alias")

    assert transfer(src, "./alias/sub") is False
    assert _read(src / "log") == "data"
    assert _read(outside / "sub" / "keep") == "original"
    assert not (outside / "sub" / "log").exists()


def test_copy_dir_rejects_parent_before_replacing_source(tmp_path):
    src = tmp_path / "parent" / "src"
    _write(src / "src", "collision")
    _write(src / "keep", "original")

    assert f.copy_dir(src, src.parent) is False
    assert _read(src / "keep") == "original"
    assert _read(src / "src") == "collision"


def test_move_and_remove_reject_directory_link_with_trailing_separator(tmp_path):
    src, outside = _make_pair(tmp_path)
    _write(src / "log", "data")
    _write(outside / "keep", "original")
    link = tmp_path / "alias"
    _link(outside, link)
    target = str(link) + os.sep

    assert f.move_dir(src, target) is False
    assert f.remove_dir(target) is False
    assert link.is_symlink()
    assert _read(src / "log") == "data"
    assert _read(outside / "keep") == "original"


def test_remove_rejects_linked_parent_even_before_dot_dot(tmp_path):
    outside, link = tmp_path / "outside", tmp_path / "alias"
    _write(outside / "sub" / "keep", "original")
    _write(outside / "sub" / "nested" / "data", "data")
    _link(outside / "sub", link)
    _write(tmp_path / "keep", "local")

    assert f.remove_dir(link / "nested") is False
    assert f.remove_file(link / "keep") is False
    assert f.remove_file(link / ".." / "keep") is False
    assert _read(outside / "sub" / "keep") == "original"
    assert _read(outside / "sub" / "nested" / "data") == "data"
    assert _read(tmp_path / "keep") == "local"


def test_file_operations_preserve_directory_syntax(tmp_path):
    log = tmp_path / "trace"
    _write(log, "original")
    path = str(log) + os.sep
    assert f.write_file(path, "new") is False
    assert f.remove_file(path) is False
    assert _read(log) == "original"


@pytest.fixture
def darwin_tmp(mocker):
    mocker.patch.object(file_operate.sys, "platform", "darwin")
    mocker.patch("os.path.islink", return_value=True)
    prefix = os.path.join(os.sep, "tmp")
    assert file_operate._SYSTEM_DIR_LINKS[prefix] == "/private/tmp"
    return prefix


@pytest.mark.parametrize("destination", ["private/tmp", "/private/tmp"])
def test_darwin_system_link_accepts_both_readlink_forms(
    mocker, darwin_tmp, destination
):
    readlink = mocker.patch("os.readlink", return_value=destination)
    path = file_operate._directory_path(os.path.join(darwin_tmp, "logs"))
    assert str(path) == "/private/tmp/logs"
    readlink.assert_called_once_with(darwin_tmp)


def test_darwin_system_link_rejects_unexpected_destination(mocker, darwin_tmp):
    mocker.patch("os.readlink", return_value="private/var")
    with pytest.raises(OSError, match="Unexpected system directory link"):
        file_operate._directory_path(os.path.join(darwin_tmp, "logs"))


@pytest.mark.parametrize("link", [False, True])
def test_copy_conflict_keeps_archive_and_continues(tmp_path, link, caplog):
    src, dst = _make_pair(tmp_path)
    saved = dst / "conflict" / "nested" / "collected.log"
    _write(saved, "previous")
    if link:
        _link("other", src / "conflict")
    else:
        _write(src / "conflict", "new")
    _write(src / "other", "ok")

    assert f.copy_dir(src, dst) is False
    assert _read(saved) == "previous"
    assert _read(dst / "other") == "ok"
    assert str(dst / "conflict") in caplog.text
    assert "Cannot replace a directory" in caplog.text


def _track_open(monkeypatch, opened):
    real_open = os.open

    def record(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        opened.append((path, flags, kwargs.get("dir_fd"), fd))
        return fd

    monkeypatch.setattr(os, "open", record)


@pytest.mark.parametrize("blocked", [False, True])
def test_write_walks_relative_to_fds_and_closes_them(
    tmp_path, monkeypatch, mocker, blocked
):
    monkeypatch.chdir(tmp_path)
    if blocked:
        _link(tmp_path, tmp_path / "first")
    opened = []
    _track_open(monkeypatch, opened)
    mkdir = mocker.spy(os, "mkdir")
    assert f.write_file("first/second/log", "text") is not blocked
    _assert_closed_no_follow(opened)
    if blocked:
        mkdir.assert_not_called()
        assert not (tmp_path / "second").exists()
        return
    paths, _, parents, fds = zip(*opened)
    assert paths == (".", "first", "second", "log")
    assert parents[1:] == fds[:-1]
    assert mkdir.call_args_list == [
        mocker.call("first", 0o750, dir_fd=fds[0]),
        mocker.call("second", 0o750, dir_fd=fds[1]),
    ]
    assert _read(tmp_path / "first" / "second" / "log") == "text"


def _assert_closed_no_follow(opened):
    assert opened
    for path, flags, _, fd in opened:
        assert flags & os.O_NOFOLLOW
        if path != "log":
            assert flags & os.O_DIRECTORY
        with pytest.raises(OSError) as error:
            os.fstat(fd)
        assert error.value.errno == errno.EBADF


def test_new_directory_swapped_for_link_before_reopen(tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    real_mkdir = os.mkdir

    def replace_after_mkdir(name, mode, *, dir_fd):
        real_mkdir(name, mode, dir_fd=dir_fd)
        os.rmdir(name, dir_fd=dir_fd)
        os.symlink(outside, name, dir_fd=dir_fd)

    monkeypatch.setattr(os, "mkdir", replace_after_mkdir)
    assert not f.write_file(tmp_path / "new" / "log", "data")
    assert (tmp_path / "new").is_symlink()
    assert not list(outside.iterdir())


@pytest.mark.parametrize("transfer", [f.copy_file_to_dir, f.move_file_to_dir])
def test_transfer_uses_open_directory_after_rename(tmp_path, monkeypatch, transfer):
    src, dst = _make_pair(tmp_path, create_dst=True)
    outside, pinned = tmp_path / "outside", tmp_path / "pinned"
    _write(src / "trace", "new")
    _write(outside / "trace", "old")
    _link(outside / "trace", dst / "trace")
    real_unlink = os.unlink

    def swap_then_unlink(name, *, dir_fd):
        assert name == "trace"
        dst.rename(pinned)
        _link(outside, dst)
        real_unlink(name, dir_fd=dir_fd)

    monkeypatch.setattr(os, "unlink", swap_then_unlink)
    assert transfer(src / "trace", dst)
    assert _read(pinned / "trace") == "new"
    assert _read(outside / "trace") == "old"


@pytest.mark.parametrize("directory", [True, False])
def test_move_across_devices_uses_pinned_destination(tmp_path, directory, mocker):
    src, dst = _make_pair(tmp_path)
    _write(src / "trace", "contents")
    mocker.patch("os.rename", side_effect=OSError(errno.EXDEV, "Cross-device link"))
    if directory:
        assert f.move_dir(src, dst)
        assert not src.exists()
    else:
        assert f.move_file_to_dir(src / "trace", dst)
    assert not (src / "trace").exists()
    assert _read(dst / "trace") == "contents"


def test_cross_device_move_preserves_source_on_special_file(tmp_path, mocker):
    src, dst = _make_pair(tmp_path)
    os.mkfifo(src / "events")
    _write(src / "trace", "contents")
    mocker.patch("os.rename", side_effect=OSError(errno.EXDEV, "Cross-device link"))
    assert not f.move_dir(src, dst)
    assert stat.S_ISFIFO(os.lstat(src / "events").st_mode)
    assert _read(src / "trace") == "contents"


@pytest.mark.parametrize("transfer", [f.copy_dir, f.move_dir])
def test_transfer_does_not_replace_link_inside_source(tmp_path, transfer):
    src, outside = _make_pair(tmp_path, create_dst=True)
    _write(src / "log", "keep")
    _link(outside, src / "archive")
    assert not transfer(src, src / "archive")
    assert (src / "archive").is_symlink()
    assert _read(src / "log") == "keep"
    assert not list(outside.iterdir())


def test_merge_preserves_special_destination(tmp_path):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "events", "data")
    os.mkfifo(dst / "events")
    assert not f.copy_dir(src, dst)
    assert stat.S_ISFIFO(os.lstat(dst / "events").st_mode)


def test_copy_dir_preserves_existing_file_target_root(tmp_path, caplog):
    src, dst = _make_pair(tmp_path)
    _write(src / "trace.log", "new")
    _write(dst, "important")
    caplog.clear()

    assert f.copy_dir(src, dst) is False
    assert dst.is_file()
    assert _read(dst) == "important"
    assert str(dst) in caplog.text
    assert "Cannot replace a file with a directory" in caplog.text


def test_copy_dir_preserves_existing_file_on_nested_dir_conflict(tmp_path, caplog):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "conflict" / "trace.log", "new")
    _write(src / "other.log", "ok")
    _write(dst / "conflict", "existing")
    caplog.clear()

    assert f.copy_dir(src, dst) is False
    assert (dst / "conflict").is_file()
    assert _read(dst / "conflict") == "existing"
    assert _read(dst / "other.log") == "ok"
    assert str(dst / "conflict") in caplog.text
    assert "Cannot replace a file with a directory" in caplog.text


@pytest.mark.parametrize("mode", [0o300, 0o330])
def test_non_readable_target_dir_supports_write_and_copy(tmp_path, mode):
    target_dir = tmp_path / f"wx_{oct(mode)}"
    target_dir.mkdir()
    src_file = tmp_path / "src.log"
    src_dir = tmp_path / "src_dir"
    move_src = tmp_path / "move_src"
    _write(src_file, "copied-file")
    _write(src_dir / "item.log", "copied-dir")
    _write(move_src / "moved.log", "moved-dir")
    os.chmod(str(target_dir), mode)
    try:
        plain_path = target_dir / "plain.txt"
        with open(plain_path, "w", encoding="utf-8") as handle:
            handle.write("plain")
        assert _read(plain_path) == "plain"
        if hasattr(os, "geteuid") and os.geteuid() != 0:
            with pytest.raises(PermissionError):
                os.open(
                    str(target_dir),
                    os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                )
        assert f.write_file(target_dir / "written.txt", "first") is True
        assert f.append_write_file(target_dir / "written.txt", "+second") is True
        assert f.create_dir(target_dir / "created") is True
        assert f.copy_file_to_dir(src_file, target_dir) is True
        assert f.copy_dir(src_dir, target_dir / "copied_tree") is True
        assert f.move_dir(move_src, target_dir / "moved_tree") is True
        assert _read(target_dir / "written.txt") == "first+second"
        assert (target_dir / "created").is_dir()
        assert _read(target_dir / "src.log") == "copied-file"
        assert _read(target_dir / "copied_tree" / "item.log") == "copied-dir"
        assert _read(target_dir / "moved_tree" / "moved.log") == "moved-dir"
        assert f.remove_dir(target_dir / "created") is True
        assert not (target_dir / "created").exists()
    finally:
        os.chmod(str(target_dir), 0o700)


def test_anchor_opens_use_search_or_path_and_remove_tree_uses_rdonly(
    tmp_path, monkeypatch
):
    target_dir = tmp_path / "work"
    _write(target_dir / "drop" / "item.txt", "bye")
    opened = []
    _track_open(monkeypatch, opened)

    assert f.write_file(target_dir / "log", "data") is True
    anchor_flags = file_operate._DIR_ANCHOR_FLAG | os.O_DIRECTORY | os.O_NOFOLLOW
    dir_opens = [flags for path, flags, _, _ in opened if path != "log"]
    assert dir_opens
    assert all(flags == anchor_flags for flags in dir_opens)

    opened.clear()
    assert f.remove_dir(target_dir / "drop") is True
    rdonly_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    drop_opens = [flags for path, flags, _, _ in opened if path == "drop"]
    parent_opens = [flags for path, flags, _, _ in opened if path != "drop"]
    assert drop_opens == [rdonly_flags]
    assert parent_opens
    assert all(flags == anchor_flags for flags in parent_opens)


@pytest.mark.parametrize("transfer", [f.copy_dir, f.move_dir])
def test_transfer_rejects_bind_mount_same_inode_alias(
    tmp_path, monkeypatch, caplog, transfer
):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "data.log", "keep-src")
    _write(dst / "data.log", "keep-dst")
    real_stat = os.stat
    shared_info = real_stat(src)

    def aliased_stat(path, *args, **kwargs):
        if kwargs.get("dir_fd") is None and os.fsdecode(path) == str(dst):
            return shared_info
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", aliased_stat)
    caplog.clear()
    assert transfer(src, dst) is False
    assert _read(src / "data.log") == "keep-src"
    assert _read(dst / "data.log") == "keep-dst"
    assert "cannot be the same" in caplog.text


@pytest.mark.parametrize("transfer", [f.copy_dir, f.move_dir])
def test_transfer_blocks_source_swapped_to_target_before_pin(
    tmp_path, monkeypatch, transfer
):
    src, dst = _make_pair(tmp_path, create_dst=True)
    parked = tmp_path / "parked"
    _write(src / "item.log", "from-src")
    _write(dst / "item.log", "keep-dst")
    real_unsafe = file_operate._has_unsafe_dir_relation

    def swap_after_check(source_path, target_path):
        result = real_unsafe(source_path, target_path)
        src.rename(parked)
        _link(dst, src)
        return result

    monkeypatch.setattr(file_operate, "_has_unsafe_dir_relation", swap_after_check)
    assert transfer(src, dst) is False
    assert _read(dst / "item.log") == "keep-dst"
    assert _read(parked / "item.log") == "from-src"


def test_copy_dir_reads_pinned_source_after_swap_to_target(tmp_path, monkeypatch):
    src, dst = _make_pair(tmp_path, create_dst=True)
    parked = tmp_path / "parked"
    _write(src / "item.log", "from-src")
    _write(dst / "item.log", "old-dst")
    _write(dst / "untouched.log", "stay")
    real_prepare = file_operate._prepare_target_entry
    swapped = []

    def swap_before_prepare(parent_fd, name, expect_dir=False):
        if not swapped:
            swapped.append(True)
            src.rename(parked)
            _link(dst, src)
        return real_prepare(parent_fd, name, expect_dir=expect_dir)

    monkeypatch.setattr(file_operate, "_prepare_target_entry", swap_before_prepare)
    assert f.copy_dir(src, dst) is True
    assert _read(dst / "item.log") == "from-src"
    assert _read(dst / "untouched.log") == "stay"


def test_move_dir_aborts_when_source_swapped_to_target_after_pin(tmp_path, monkeypatch):
    src, dst = _make_pair(tmp_path, create_dst=True)
    parked = tmp_path / "parked"
    _write(src / "new.log", "from-src")
    _write(dst / "keep.log", "keep-dst")
    real_check = file_operate._check_move_target

    def swap_after_pin(*args, **kwargs):
        result = real_check(*args, **kwargs)
        src.rename(parked)
        _link(dst, src)
        return result

    monkeypatch.setattr(file_operate, "_check_move_target", swap_after_pin)
    assert f.move_dir(src, dst) is False
    assert _read(dst / "keep.log") == "keep-dst"
    assert not (dst / "new.log").exists()
    assert _read(parked / "new.log") == "from-src"


def test_cross_device_move_preserves_existing_target_on_special_file(tmp_path, mocker):
    src, dst = _make_pair(tmp_path, create_dst=True)
    os.mkfifo(src / "events")
    _write(src / "trace", "contents")
    _write(dst / "keep", "existing-target")
    mocker.patch("os.rename", side_effect=OSError(errno.EXDEV, "Cross-device link"))

    assert f.move_dir(src, dst) is False
    assert _read(dst / "keep") == "existing-target"
    assert not (dst / "trace").exists()
    assert stat.S_ISFIFO(os.lstat(src / "events").st_mode)
    assert _read(src / "trace") == "contents"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dst", "src"]


def test_move_dir_rolls_back_staged_source_on_swap_failure(tmp_path, mocker):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "data.log", "src-payload")
    _write(dst / "keep.log", "dst-keep")
    mocker.patch.object(
        file_operate,
        "_swap_staged_target",
        side_effect=OSError(errno.ENOTEMPTY, "Directory not empty"),
    )

    assert f.move_dir(src, dst) is False
    assert _read(src / "data.log") == "src-payload"
    assert _read(dst / "keep.log") == "dst-keep"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dst", "src"]


def test_move_dir_logs_staged_path_when_rollback_also_fails(tmp_path, mocker, caplog):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "data.log", "src-payload")
    _write(dst / "keep.log", "dst-keep")
    real_rename = os.rename
    calls = []

    def fail_rollback(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) == 1:
            return real_rename(*args, **kwargs)
        raise PermissionError(errno.EACCES, "Rollback denied")

    mocker.patch("os.rename", side_effect=fail_rollback)
    mocker.patch.object(
        file_operate,
        "_swap_staged_target",
        side_effect=OSError(errno.ENOTEMPTY, "Directory not empty"),
    )
    caplog.clear()

    assert f.move_dir(src, dst) is False
    assert _read(dst / "keep.log") == "dst-keep"
    staged = [p for p in tmp_path.iterdir() if ".asys_tmp_" in p.name]
    assert len(staged) == 1
    assert str(staged[0]) in caplog.text
    assert _read(staged[0] / "data.log") == "src-payload"


def test_cross_device_move_cleans_staging_copy_on_swap_failure(tmp_path, mocker):
    src, dst = _make_pair(tmp_path, create_dst=True)
    _write(src / "data.log", "src-payload")
    _write(dst / "keep.log", "dst-keep")
    mocker.patch("os.rename", side_effect=OSError(errno.EXDEV, "Cross-device link"))
    mocker.patch.object(
        file_operate,
        "_swap_staged_target",
        side_effect=OSError(errno.ENOTEMPTY, "Directory not empty"),
    )

    assert f.move_dir(src, dst) is False
    assert _read(src / "data.log") == "src-payload"
    assert _read(dst / "keep.log") == "dst-keep"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["dst", "src"]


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


def test_remove_dir_handles_deep_directory_tree_without_recursion_error(tmp_path):
    depth = 1000
    with _ensure_nofile_limit(depth + 128):
        root = tmp_path / "deep_tree"
        root.mkdir()
        cur = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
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

        assert f.remove_dir(root) is True
        assert not root.exists()
