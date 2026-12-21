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

import configparser
import csv
import errno
import os
import secrets
import shutil
import stat
import sys
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path

from common.log import log_error, log_debug, log_warning
from common.const import CONFIG_TABLE_FILE

__all__ = ["FileOperate", "MOVE_MODE", "COPY_MODE"]

MOVE_MODE = "m"
COPY_MODE = "c"
ENCODE_UTF_8 = "utf-8"

_SYSTEM_DIR_LINKS = {
    os.path.join(os.sep, name): os.path.join(os.sep, "private", name)
    for name in ("tmp", "var", "etc")
}

_SPECIAL_FILE_TYPES = {
    stat.S_IFIFO: "FIFO",
    stat.S_IFSOCK: "socket",
    stat.S_IFBLK: "block device",
    stat.S_IFCHR: "character device",
}
_SUPPORTED_FILE_TYPES = frozenset((stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK))
_DIR_ANCHOR_FLAG = getattr(os, "O_PATH", getattr(os, "O_SEARCH", os.O_RDONLY))


def _special_file_kind(mode):
    file_type = stat.S_IFMT(mode)
    if file_type in _SPECIAL_FILE_TYPES:
        return _SPECIAL_FILE_TYPES[file_type]
    if file_type not in _SUPPORTED_FILE_TYPES:
        return "special file"
    return None


def _directory_path(path):
    directory = Path(os.fsdecode(path))
    if sys.platform != "darwin" or not directory.is_absolute():
        return directory
    prefix = os.path.join(*directory.parts[:2])
    allowed = _SYSTEM_DIR_LINKS.get(prefix)
    if not allowed:
        return directory
    return _system_directory(directory, prefix, allowed)


def _system_directory(directory, prefix, allowed):
    if os.path.islink(prefix):
        target = os.path.normpath(
            os.path.join(os.path.dirname(prefix), os.readlink(prefix))
        )
        if target != allowed:
            raise OSError(f"Unexpected system directory link: {prefix} -> {target}")
        # Walk the trusted destination itself, never reopen the link.
        return Path(allowed).joinpath(*directory.parts[2:])
    return directory


def _open_directory(name, parent_fd, create, readable=False):
    access = os.O_RDONLY if readable else _DIR_ANCHOR_FLAG
    flags = access | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            raise
    with suppress(FileExistsError):
        os.mkdir(name, 0o750, dir_fd=parent_fd)
    return os.open(name, flags, dir_fd=parent_fd)


@contextmanager
def _directory_fd(path, *, create=False, parent_fd=None):
    directory = _directory_path(path)
    parts = iter(directory.parts)
    start = next(parts) if directory.anchor else "."
    fd = _open_directory(start, parent_fd, False)
    try:
        for part in parts:
            previous = fd
            fd = _open_directory(part, previous, create)
            os.close(previous)
        yield fd
    finally:
        os.close(fd)


def _entry_stat(parent_fd, name):
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _prepare_target_entry(parent_fd, name, expect_dir=False):
    entry = _entry_stat(parent_fd, name)
    if entry is None:
        return
    _replace_entry(parent_fd, name, entry, expect_dir)


def _replace_entry(parent_fd, name, entry, expect_dir=False):
    if _special_file_kind(entry.st_mode):
        raise OSError(f"Cannot replace special file: {name}")
    if expect_dir:
        _replace_dir_entry(parent_fd, name, entry)
        return
    if stat.S_ISDIR(entry.st_mode):
        raise IsADirectoryError(
            errno.EISDIR, "Cannot replace a directory during merge", name
        )
    os.unlink(name, dir_fd=parent_fd)


def _replace_dir_entry(parent_fd, name, entry):
    if stat.S_ISDIR(entry.st_mode):
        return
    if stat.S_ISLNK(entry.st_mode):
        os.unlink(name, dir_fd=parent_fd)
        return
    raise FileExistsError(errno.EEXIST, "Cannot replace a file with a directory", name)


def _open_no_follow(name, flags, *, parent_fd, mode=0o666):
    return os.open(name, flags | os.O_NOFOLLOW, mode, dir_fd=parent_fd)


@contextmanager
def _source_dir_fd(path):
    fd = os.open(os.fsdecode(path), os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield fd
    finally:
        os.close(fd)


def _assert_distinct_dir_entry(source_stat, parent_fd, name, source_path):
    entry = _entry_stat(parent_fd, name)
    if entry is not None and os.path.samestat(source_stat, entry):
        raise OSError(f"Source and target directories are the same: {source_path}")
    return entry


def _assert_distinct_dir_fd(source_stat, target_fd, source_path):
    if os.path.samestat(source_stat, os.fstat(target_fd)):
        raise OSError(f"Source and target directories are the same: {source_path}")


def _copy_regular(source, parent_fd, name, source_fd=None):
    dst_opener = partial(_open_no_follow, parent_fd=parent_fd, mode=0o600)
    src_opener = (
        partial(_open_no_follow, parent_fd=source_fd, mode=0)
        if source_fd is not None
        else None
    )
    with open(source, "rb", opener=src_opener) as src:
        with open(name, "xb", opener=dst_opener) as dst:
            info = os.fstat(src.fileno())
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fchmod(dst.fileno(), stat.S_IMODE(info.st_mode))
            os.utime(dst.fileno(), ns=(info.st_atime_ns, info.st_mtime_ns))


def _handle_special_entry(special_kind, source_path, moving):
    if moving:
        raise OSError(f"Cannot move special file ({special_kind}): {source_path}")
    log_warning(f"Skip special file ({special_kind}): {source_path}")


def _copy_entry(source_fd, child, source_path, target_path, parent_fd, moving):
    mode = os.stat(child, dir_fd=source_fd, follow_symlinks=False).st_mode
    special_kind = _special_file_kind(mode)
    if special_kind is not None:
        _handle_special_entry(special_kind, source_path, moving)
        return
    if stat.S_ISDIR(mode):
        with _readable_dir_fd(source_fd, child) as child_fd:
            _copytree_merge_fd(child_fd, source_path, target_path, parent_fd, moving)
        return
    _copy_leaf(source_fd, child, parent_fd, os.path.basename(target_path), mode)


def _copy_leaf(source_fd, child, parent_fd, name, mode):
    _prepare_target_entry(parent_fd, name)
    if stat.S_ISLNK(mode):
        os.symlink(os.readlink(child, dir_fd=source_fd), name, dir_fd=parent_fd)
    else:
        _copy_regular(child, parent_fd, name, source_fd=source_fd)


def _record_copy_error(errors, source_entry, target_entry, err):
    if isinstance(err, shutil.Error) and err.args and isinstance(err.args[0], list):
        errors.extend(err.args[0])
        return
    errors.append((source_entry, target_entry, str(err)))


def _normalize_path(path):
    if not path:
        return ""
    norm_path = os.path.normpath(path)
    try:
        return os.path.commonpath([norm_path])
    except ValueError:
        return norm_path


def _is_subpath(parent_path, child_path):
    if not parent_path or not child_path:
        return False
    norm_parent = _normalize_path(parent_path)
    norm_child = _normalize_path(child_path)
    try:
        return os.path.commonpath([norm_parent, norm_child]) == norm_parent
    except ValueError:
        return False


def _is_same_directory(source_path, target_path):
    try:
        return os.path.samestat(os.stat(source_path), os.stat(target_path))
    except OSError:
        return False


def _check_target_inside_source(norm_source, norm_target, same_inode=False):
    if norm_target == norm_source or same_inode:
        log_error(
            "The source and target directories cannot be the same. "
            f"Source: {norm_source}, target: {norm_target}."
        )
        return True
    if _is_subpath(norm_source, norm_target):
        log_error(
            "The output directory cannot be in the data directory. "
            f"Source: {norm_source}, target: {norm_target}."
        )
        return True
    return False


def _has_unsafe_dir_relation(source_dir_path, target_dir_path):
    source = os.fsdecode(source_dir_path)
    norm_source = _normalize_path(os.path.realpath(source))
    target = os.path.normpath(os.fsdecode(target_dir_path))
    norm_target = _normalize_path(os.path.realpath(target))
    if _check_target_inside_source(
        norm_source, norm_target, same_inode=_is_same_directory(source, target)
    ):
        return True
    if _is_subpath(norm_target, norm_source):
        log_error(
            "The source directory cannot be in the target directory. "
            f"Source: {norm_source}, target: {norm_target}."
        )
        return True
    if os.path.islink(target):
        # A link inside the source becomes a real directory during replacement.
        parent, name = os.path.split(target)
        return _check_target_inside_source(
            norm_source, os.path.join(os.path.realpath(parent), name)
        )
    return False


def _is_readable_path(path, kind_check):
    return bool(
        path and os.path.exists(path) and os.access(path, os.R_OK) and kind_check(path)
    )


def _can_transfer(source_path, target_path, kind_check):
    if not target_path:
        return False
    return _is_readable_path(source_path, kind_check)


def _transfer_file(source, target_dir, moving):
    name = os.fsdecode(os.path.basename(source))
    with _directory_fd(target_dir, create=True) as fd:
        entry = _entry_stat(fd, name)
        if entry is not None:
            _check_file_target(source, entry, moving)
            _replace_entry(fd, name, entry)
        if moving:
            _move_file_entry(source, fd, name)
        else:
            _copy_regular(source, fd, name)


def _check_file_target(source, entry, moving):
    source_info = os.stat(source, follow_symlinks=not stat.S_ISLNK(entry.st_mode))
    if os.path.samestat(source_info, entry):
        raise shutil.SameFileError(f"Source and destination are the same: {source}")
    if stat.S_ISLNK(entry.st_mode):
        return
    if moving:
        raise FileExistsError(f"Destination already exists: {os.path.basename(source)}")


@contextmanager
def _readable_dir_fd(parent_fd, name):
    fd = _open_directory(name, parent_fd, False, readable=True)
    try:
        yield fd
    finally:
        os.close(fd)


def _push_remove_frame(stack, parent_fd, name):
    fd = _open_directory(name, parent_fd, False, readable=True)
    try:
        children = iter(os.listdir(fd))
    except BaseException:
        os.close(fd)
        raise
    stack.append((parent_fd, name, fd, children))


def _step_remove_frame(stack):
    parent_fd, name, fd, children = stack[-1]
    child = next(children, None)
    if child is None:
        stack.pop()
        os.close(fd)
        os.rmdir(name, dir_fd=parent_fd)
        return
    entry = _entry_stat(fd, child)
    if entry is None:
        return
    if stat.S_ISDIR(entry.st_mode):
        _push_remove_frame(stack, fd, child)
    else:
        os.unlink(child, dir_fd=fd)


def _remove_tree(parent_fd, name):
    stack = []
    try:
        _push_remove_frame(stack, parent_fd, name)
        while stack:
            _step_remove_frame(stack)
    finally:
        for _, _, fd, _ in reversed(stack):
            os.close(fd)


def _temp_entry_name(name, tag):
    return f".{name}.asys_{tag}_{os.getpid()}_{secrets.token_hex(4)}"


def _remove_entry_fd(parent_fd, name):
    entry = _entry_stat(parent_fd, name)
    if entry is None:
        return
    if stat.S_ISDIR(entry.st_mode):
        _remove_tree(parent_fd, name)
    else:
        os.unlink(name, dir_fd=parent_fd)


def _check_move_target(source_stat, parent_fd, name, trailing_slash, source_path):
    entry = _assert_distinct_dir_entry(source_stat, parent_fd, name, source_path)
    if entry is None:
        return False
    if trailing_slash and not stat.S_ISDIR(entry.st_mode):
        raise NotADirectoryError(f"Expected a directory: {name}")
    return True


def _verify_source_inode(source_path, source_stat):
    if not os.path.samestat(os.stat(source_path), source_stat):
        raise OSError(f"Source directory changed during move: {source_path}")


def _copy_to_staging(source_fd, source_path, parent_fd, staging_name):
    try:
        _copytree_merge_fd(source_fd, source_path, staging_name, parent_fd, moving=True)
    except BaseException:
        with suppress(OSError):
            _remove_entry_fd(parent_fd, staging_name)
        raise


def _stage_move_dir(source_fd, source_path, source_stat, parent_fd, staging_name):
    _verify_source_inode(source_path, source_stat)
    try:
        os.rename(source_path, staging_name, dst_dir_fd=parent_fd)
        return False
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    _copy_to_staging(source_fd, source_path, parent_fd, staging_name)
    return True


def _swap_staged_target(parent_fd, staging_name, name, has_target):
    if not has_target:
        os.replace(staging_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        return
    backup_name = _temp_entry_name(name, "bak")
    os.replace(name, backup_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
    try:
        os.replace(staging_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
    except BaseException:
        with suppress(OSError):
            os.replace(backup_name, name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
        raise
    _remove_entry_fd(parent_fd, backup_name)


def _rollback_staged_move(
    parent_fd, parent_dir, staging_name, source_path, copied, exc
):
    if copied:
        with suppress(OSError):
            _remove_entry_fd(parent_fd, staging_name)
        raise exc
    try:
        os.rename(staging_name, source_path, src_dir_fd=parent_fd)
    except OSError as rollback_exc:
        staged_path = (
            os.path.join(parent_dir, staging_name) if parent_dir else staging_name
        )
        raise OSError(
            f"Swap failed ({exc}); rollback to {source_path} failed ({rollback_exc}); "
            f"staged source remains at {staged_path}"
        ) from exc
    raise exc


def _move_directory(
    source_fd, source_path, parent_fd, parent_dir, name, trailing_slash
):
    source_stat = os.fstat(source_fd)
    has_target = _check_move_target(
        source_stat, parent_fd, name, trailing_slash, source_path
    )
    staging_name = _temp_entry_name(name, "tmp")
    copied = _stage_move_dir(
        source_fd, source_path, source_stat, parent_fd, staging_name
    )
    try:
        _swap_staged_target(parent_fd, staging_name, name, has_target)
    except BaseException as exc:
        _rollback_staged_move(
            parent_fd, parent_dir, staging_name, source_path, copied, exc
        )
    if copied:
        _verify_source_inode(source_path, source_stat)
        shutil.rmtree(source_path)


def _copy_file_entry(source, parent_fd, name):
    _prepare_target_entry(parent_fd, name)
    if stat.S_ISLNK(os.lstat(source).st_mode):
        os.symlink(os.readlink(source), name, dir_fd=parent_fd)
    else:
        _copy_regular(source, parent_fd, name)


def _move_file_entry(source, parent_fd, name):
    try:
        os.rename(source, name, dst_dir_fd=parent_fd)
        return
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
    _copy_file_entry(source, parent_fd, name)
    os.unlink(source)


def _can_remove_dir(dir_path):
    if not os.access(dir_path, os.F_OK):
        log_debug("dir: {0} does not exist, no need to remove.".format(dir_path))
        return False
    if not os.access(dir_path, os.W_OK):
        log_debug("dir: {0} is not writable, cannot remove.".format(dir_path))
        return False
    return True


def _copytree_merge(source_dir, target_dir, parent_fd, moving=False):
    """Pin source_dir before touching target_dir, then merge via directory fds."""
    with _source_dir_fd(source_dir) as src_fd:
        _copytree_merge_fd(src_fd, source_dir, target_dir, parent_fd, moving)


def _copy_child_entry(source_fd, child, source_dir, target_dir, fd, moving, errors):
    source = os.path.join(source_dir, child)
    target = os.path.join(target_dir, child)
    try:
        _copy_entry(source_fd, child, source, target, fd, moving)
    except (shutil.Error, OSError) as exc:
        _record_copy_error(errors, source, target, exc)


def _copytree_merge_fd(source_fd, source_dir, target_dir, parent_fd, moving=False):
    """Merge entries from a pinned source fd into a pinned target directory."""
    name = os.path.basename(target_dir)
    source_stat = os.fstat(source_fd)
    _assert_distinct_dir_entry(source_stat, parent_fd, name, source_dir)
    _prepare_target_entry(parent_fd, name, expect_dir=True)
    errors = []
    with _directory_fd(name, parent_fd=parent_fd, create=True) as fd:
        _assert_distinct_dir_fd(source_stat, fd, source_dir)
        for child in os.listdir(source_fd):
            _copy_child_entry(
                source_fd, child, source_dir, target_dir, fd, moving, errors
            )
    if errors:
        raise shutil.Error(errors)


def _target_parts(path):
    parent, name = os.path.split(os.fsdecode(path))
    if name in ("", ".", ".."):
        raise IsADirectoryError(f"Expected a named entry: {path}")
    return parent, name


def _write_text(file_path, info, mode, operation):
    if not file_path:
        return False
    try:
        parent, name = _target_parts(file_path)
        with _directory_fd(parent, create=True) as fd:
            opener = partial(_open_no_follow, parent_fd=fd)
            with open(name, mode=mode, encoding=ENCODE_UTF_8, opener=opener) as output:
                output.write(info)
    except OSError as exc:
        log_error(f'{operation} file: "{file_path}" failed, error: {exc}.')
        return False
    return True


def _delete_intermediate(inter_dir):
    if not inter_dir or not os.path.exists(inter_dir):
        return
    if not FileOperate.remove_dir(inter_dir):
        log_error(
            f'Delete intermediate: "{inter_dir}" failed in asys clean work. '
            "FileOperate.remove_dir returned False."
        )


def _split_values(value):
    return [item.strip() for item in value.split(",") if item.strip()]


class FileOperate:
    @staticmethod
    def check_file(file_path):
        if not file_path:
            return False
        return os.path.isfile(file_path)

    @staticmethod
    def check_dir(dir_path):
        if not dir_path:
            return False
        return os.path.isdir(dir_path)

    @staticmethod
    def check_exists(path):
        if not path:
            return False
        return os.path.exists(path)

    @staticmethod
    def check_empty(path):
        if not path:
            return True
        if os.path.exists(path) and os.path.isdir(path):
            return not os.listdir(path)
        return True

    @staticmethod
    def check_access(path, mode=os.F_OK):
        if not path:
            return False
        return os.access(path, mode)  # mode: F_OK, R_OK, W_OK, X_OK

    @staticmethod
    def remove_file(file_path):
        if not file_path:
            return False
        try:
            parent, name = _target_parts(file_path)
            with _directory_fd(parent) as fd:
                os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            return False
        except OSError as exc:
            log_warning(f"Remove file {file_path} failed, {exc}")
            return False
        return True

    @staticmethod
    def create_dir(dir_path, exist_ok=False):
        try:
            if exist_ok and dir_path:
                with _directory_fd(dir_path, create=True):
                    return True
            parent, name = _target_parts(os.fsdecode(dir_path).rstrip(os.sep))
            with _directory_fd(parent, create=True) as fd:
                os.mkdir(name, 0o750, dir_fd=fd)
            return True
        except OSError as e:
            log_warning(f"Failed to create directory {dir_path}, error is {e}")
            return False

    @staticmethod
    def remove_dir(dir_path):
        if not dir_path:
            return False
        try:
            parent, name = _target_parts(os.fsdecode(dir_path).rstrip(os.sep))
            if not _can_remove_dir(dir_path):
                return False
            with _directory_fd(parent) as fd:
                _remove_tree(fd, name)
        except OSError as exc:
            log_warning(f"Remove directory {dir_path} failed, {exc}")
            return False
        return True

    @staticmethod
    def walk_dir(dir_path):
        if not dir_path or not os.access(dir_path, os.R_OK):
            return False
        f = os.walk(dir_path)
        return f

    @staticmethod
    def list_dir(dir_path):
        if not os.access(dir_path, os.R_OK):
            return False
        f = os.listdir(dir_path)
        return f

    @staticmethod
    def write_file(file_path, info):
        """Write info to file. Returns True on success, False on any failure
        (empty path, directory creation failure, or OSError while writing)."""
        return _write_text(file_path, info, "w", "Write")

    @staticmethod
    def append_write_file(file_path, info):
        """Append info to file. Returns True on success, False on any failure
        (empty path, directory creation failure, or OSError while writing)."""
        return _write_text(file_path, info, "a", "Append")

    @staticmethod
    def is_dep_row(row):
        """Whether a dependent_package.csv row can be used at all.

        csv.reader keeps a blank line as [] and a comment or half-written line
        as a single-column row; both used to raise IndexError on row[1].
        """
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            return False
        name = row[0]
        return bool(name.strip()) and not name.lstrip().startswith("#")

    @staticmethod
    def read_file(file_path):
        if file_path.endswith(".ini"):
            cf = configparser.ConfigParser()
            cf.read(file_path, encoding=ENCODE_UTF_8)
            return cf
        elif file_path.endswith(".csv"):
            csv_buf = []
            with open(file_path, mode="r", encoding=ENCODE_UTF_8) as f:
                reader = csv.reader(f)
                for row in reader:
                    csv_buf.append(row)
            return csv_buf
        else:
            with open(file_path, mode="r", encoding=ENCODE_UTF_8) as f:
                file_buf = f.read()
            return file_buf

    @staticmethod
    def delete_dirs(dir_list):
        if not dir_list:
            return
        for inter_dir in dir_list:
            _delete_intermediate(inter_dir)

    @staticmethod
    def copy_file_to_dir(source_file_path, target_dir_path):
        if not _can_transfer(source_file_path, target_dir_path, os.path.isfile):
            return False
        try:
            _transfer_file(source_file_path, target_dir_path, moving=False)
        except (shutil.Error, OSError) as exc:
            log_error(
                f"Copy file {source_file_path} to {target_dir_path} failed, {exc}"
            )
            return False
        return True

    @staticmethod
    def copy_dir(source_dir_path, target_dir_path):
        if not _can_transfer(source_dir_path, target_dir_path, os.path.isdir):
            return False
        try:
            if _has_unsafe_dir_relation(source_dir_path, target_dir_path):
                return False
            target = os.fsdecode(target_dir_path).rstrip(os.sep)
            parent, _ = _target_parts(target)
            with _directory_fd(parent, create=True) as fd:
                _copytree_merge(os.fsdecode(source_dir_path), target, fd)
        except (shutil.Error, OSError) as exc:
            log_error(
                f"Copy directory {source_dir_path} to {target_dir_path} failed, {exc}"
            )
            return False
        return True

    @staticmethod
    def move_file_to_dir(source_file_path, target_dir_path):
        if not _can_transfer(source_file_path, target_dir_path, os.path.isfile):
            return False
        try:
            _transfer_file(source_file_path, target_dir_path, moving=True)
        except (shutil.Error, OSError) as exc:
            log_error(
                f"Move file {source_file_path} to {target_dir_path} failed, {exc}"
            )
            return False
        return True

    @staticmethod
    def move_dir(source_dir_path, target_dir_path):
        if not _can_transfer(source_dir_path, target_dir_path, os.path.isdir):
            return False
        try:
            if _has_unsafe_dir_relation(source_dir_path, target_dir_path):
                return False
            source = os.fsdecode(source_dir_path)
            target = os.fsdecode(target_dir_path)
            parent, name = _target_parts(target.rstrip(os.sep))
            with _source_dir_fd(source) as src_fd:
                with _directory_fd(parent, create=True) as fd:
                    _move_directory(
                        src_fd, source, fd, parent, name, target.endswith(os.sep)
                    )
        except (shutil.Error, OSError) as exc:
            log_error(
                f"Move directory {source_dir_path} to {target_dir_path} failed, {exc}"
            )
            return False
        return True

    @staticmethod
    def collect_file_to_dir(source_file_path, target_dir_path, mode):
        if mode == MOVE_MODE:  # move mode
            return FileOperate.move_file_to_dir(source_file_path, target_dir_path)
        elif mode == COPY_MODE:  # copy mode
            return FileOperate.copy_file_to_dir(source_file_path, target_dir_path)
        else:
            log_error(
                f"Unknown mode {mode} in collect file "
                f"from {source_file_path} to {target_dir_path}, supported modes: "
                f"{MOVE_MODE} (move), {COPY_MODE} (copy)."
            )
            return False

    @staticmethod
    def collect_dir(source_dir_path, target_dir_path, mode):
        if mode == MOVE_MODE:  # move mode
            return FileOperate.move_dir(source_dir_path, target_dir_path)
        elif mode == COPY_MODE:  # copy mode
            return FileOperate.copy_dir(source_dir_path, target_dir_path)
        else:
            log_error(
                f"Unknown mode {mode} in collect directory "
                f"from {source_dir_path} to {target_dir_path}, supported modes: "
                f"{MOVE_MODE} (move), {COPY_MODE} (copy)."
            )
            return False

    @staticmethod
    def check_valid_dir(dir_path):
        if not (
            os.path.exists(dir_path)
            and os.path.isdir(dir_path)
            and os.access(dir_path, os.R_OK)
        ):
            return False
        return bool(os.listdir(dir_path))

    def read_config(self):
        if not os.path.isfile(CONFIG_TABLE_FILE):
            log_error(
                f"Error: The file {CONFIG_TABLE_FILE} does not exist, please check env."
            )
            return {}
        try:
            return self._read_config()
        except PermissionError:
            log_error(f"Error: Permission denied for file {CONFIG_TABLE_FILE}.")
            return {}
        except (csv.Error, IndexError, ValueError) as exc:
            log_error(f"Error: {CONFIG_TABLE_FILE} format or content is invalid, {exc}")
            return {}

    @staticmethod
    def _read_config():
        """读取config配置清单并解析成字典"""
        config_table = {}

        with open(CONFIG_TABLE_FILE, newline="", encoding="utf-8") as f:
            data = csv.reader(f)
            header = next(data, [])
            if len(header) < 4:
                raise csv.Error("configuration table header is missing or incomplete")
            _, cfg_get, cfg_set, cfg_restore = map(str.strip, header[:4])
            for row_number, row in enumerate(data, start=2):
                if len(row) < 4:
                    raise csv.Error(
                        f"configuration table row {row_number} is incomplete"
                    )
                config_table[row[0].strip()] = {
                    cfg_get: _split_values(row[1]),
                    cfg_set: _split_values(row[2]),
                    cfg_restore: _split_values(row[3]),
                }
        return config_table
