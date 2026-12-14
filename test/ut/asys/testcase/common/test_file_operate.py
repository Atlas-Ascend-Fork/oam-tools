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

import tempfile
# pylint: disable=protected-access,redefined-outer-name,attribute-defined-outside-init,unused-argument,broad-exception-caught,unused-import,unused-variable,redefined-builtin,reimported,no-member,function-redefined,possibly-used-before-assignment,no-self-argument,too-many-function-args,unexpected-keyword-arg,no-value-for-parameter  # pytest fixture/mock/cleanup patterns

import logging
import os
import csv
from pathlib import Path
from unittest.mock import patch

import pytest
from testcase.conftest import ut_root_path


from common import FileOperate as f
from common import file_operate
from ..conftest import AssertTest


def setup_module():
    print("TestFileOperate ut test start.")  # noqa: T201  # test diagnostic output


def teardown_module():
    logging.info("TestFileOperate ut test finish.")


class TestFileOperate(AssertTest):
    test_file_path = os.path.join(ut_root_path, "test_file")

    def setup_method(self):
        testfile = Path(self.test_file_path)
        testfile.touch(exist_ok=True)
        self.fp = open(testfile, encoding="utf-8")

    def teardown_method(self):
        if not self.fp.closed:
            self.fp.close()
        if os.path.exists(self.test_file_path):
            os.remove(self.test_file_path)

    def test_check_file_success(self, mocker):
        mocker.patch("os.path.isfile", return_value=True)
        self.assertTrue(f.check_file(__file__))

    def test_check_file_failed(self, mocker):
        mocker.patch("os.path.isfile", return_value=False)
        self.assertTrue(not f.check_file(__file__))

    def test_check_dir_success(self, mocker):
        mocker.patch("os.path.isdir", return_value=True)
        self.assertTrue(f.check_dir(ut_root_path))

    def test_check_dir_failed(self, mocker):
        mocker.patch("os.path.isdir", return_value=False)
        self.assertTrue(not f.check_dir(ut_root_path))

    def test_create_dir_success(self, mocker):
        mocker.patch("os.makedirs", return_value=True)
        self.assertTrue(f.create_dir("./test_dir"))

    def test_create_dir_failed(self, mocker, caplog):
        mocker.patch("os.makedirs", side_effect=OSError("permission denied"))
        self.assertTrue(not f.create_dir("./test_dir"))
        # The reason of the failure must be visible at the default log level,
        # callers only report that creating their directory failed.
        assert (
            "Failed to create directory ./test_dir, error is permission denied"
            in caplog.text
        )
        warning_records = [
            record for record in caplog.records if record.levelname == "WARNING"
        ]
        self.assertTrue(len(warning_records) == 1)

    def test_remove_dir_success(self, mocker):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("shutil.rmtree", return_value=True)
        self.assertTrue(f.remove_dir("./test_dir"))

    @pytest.mark.parametrize(
        "access_set, output",
        [
            ([False, False], False),
            ([True, False], False),
        ],
    )
    def test_remove_dir_failed(self, access_set, output, mocker):
        mocker.patch("os.access", side_effect=access_set)
        mocker.patch("shutil.rmtree", return_value=True)
        self.assertTrue(not f.remove_dir("./test_dir"))

    @pytest.mark.parametrize(
        "remove_dir, err_res",
        [
            (True, False),
            (False, True),
        ],
    )
    def test_delete_dirs(self, remove_dir, err_res, mocker, capsys, caplog):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("common.FileOperate.remove_dir", return_value=remove_dir)
        f.delete_dirs(["./test1", "./test2"])
        self.assertTrue(("failed in asys clean work" in caplog.text) == err_res)

    def test_walk_dir_success(self, mocker):
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.walk", return_value=[])
        self.assertTrue(f.walk_dir("./test_dir") == [])

    def test_walk_dir_failed(self, mocker):
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.walk_dir("./test_dir"))

    def test_list_dir_success(self, mocker):
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.listdir", return_value=[])
        self.assertTrue(f.list_dir("./test_dir") == [])

    def test_list_dir_failed(self, mocker):
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.list_dir("./test_dir"))

    def test_copy_dir_success(self, mocker):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.path.isdir", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("common.file_operate._copytree_merge")
        self.assertTrue(f.copy_dir("./test_src", "./test_dst"))

    def test_copy_dir_into_existing_target_keeps_going(self, tmp_path, mocker):
        # The asys output tree is created before collect runs, so copy_dir
        # regularly meets an existing target; copytree without dirs_exist_ok
        # raised FileExistsError and crashed the whole collection. The merge
        # copy is written for the Python 3.7 baseline (dirs_exist_ok needs
        # 3.8), so it must also merge nested directories.
        source = tmp_path / "src"
        target = tmp_path / "dst"
        (source / "sub").mkdir(parents=True)
        target.mkdir()
        (source / "a.txt").write_text("a", encoding="utf-8")
        (source / "sub" / "b.txt").write_text("b", encoding="utf-8")
        (target / "old.txt").write_text("old", encoding="utf-8")

        self.assertTrue(f.copy_dir(str(source), str(target)))
        self.assertTrue((target / "a.txt").read_text(encoding="utf-8") == "a")
        self.assertTrue((target / "sub" / "b.txt").read_text(encoding="utf-8") == "b")
        # pre-existing target content is preserved (merge, not replace)
        self.assertTrue((target / "old.txt").read_text(encoding="utf-8") == "old")

    def test_copy_dir_copies_symlinks_as_links(self, tmp_path):
        # A symlinked directory used to fall into copy2 (open() on a
        # directory raises IsADirectoryError), failing the whole copy and
        # losing the remaining entries. Links are now copied as links.
        source = tmp_path / "src"
        target = tmp_path / "dst"
        source.mkdir()
        linked_dir = tmp_path / "linked_dir"
        linked_file = tmp_path / "linked_file.txt"
        linked_dir.mkdir()
        linked_file.write_text("linked", encoding="utf-8")
        os.symlink(linked_dir, source / "link_to_dir")
        os.symlink(linked_file, source / "link_to_file.txt")
        (source / "plain.txt").write_text("plain", encoding="utf-8")

        self.assertTrue(f.copy_dir(str(source), str(target)))
        self.assertTrue(os.readlink(str(target / "link_to_dir")) == str(linked_dir))
        self.assertTrue(
            os.readlink(str(target / "link_to_file.txt")) == str(linked_file)
        )
        # entries after the link are still copied
        self.assertTrue((target / "plain.txt").read_text(encoding="utf-8") == "plain")

    def test_copy_dir_continues_after_first_entry_failure(self, tmp_path, mocker):
        # copytree collects per-entry errors and keeps copying the rest,
        # then raises one shutil.Error; the merge copy must do the same, or
        # a single unreadable entry would lose every entry after it. The
        # failure is mocked (not chmod 000) so the test also holds when UT
        # runs as root, where file read permissions are not enforced.
        source = tmp_path / "src"
        target = tmp_path / "dst"
        source.mkdir()
        (source / "first.txt").write_text("1", encoding="utf-8")
        (source / "second.txt").write_text("2", encoding="utf-8")
        nested = source / "sub"
        nested.mkdir()
        (nested / "third.txt").write_text("3", encoding="utf-8")
        real_copy2 = file_operate.shutil.copy2

        def fail_on_first(src, dst):
            if os.path.basename(src) == "first.txt":
                raise PermissionError(13, "Permission denied")
            real_copy2(src, dst)

        mocker.patch.object(file_operate.shutil, "copy2", side_effect=fail_on_first)

        self.assertTrue(not f.copy_dir(str(source), str(target)))
        # the entries around the failed one are still copied
        self.assertTrue((target / "second.txt").read_text(encoding="utf-8") == "2")
        self.assertTrue(
            (target / "sub" / "third.txt").read_text(encoding="utf-8") == "3"
        )

    def test_copy_dir_copytree_oserror_returns_false(self, tmp_path, mocker, caplog):
        # A read failure under the source tree surfaces as OSError from the
        # merge copy; copy_dir must report False instead of propagating it.
        source = tmp_path / "src"
        target = tmp_path / "dst"
        source.mkdir()
        mocker.patch(
            "common.file_operate._copytree_merge",
            side_effect=PermissionError(13, "Permission denied"),
        )

        self.assertTrue(not f.copy_dir(str(source), str(target)))
        self.assertTrue("Permission denied" in caplog.text)

    def test_copy_dir_failed(self, mocker):
        mocker.patch("common.file_operate._copytree_merge")
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch("os.access", return_value=True)
        self.assertTrue(not f.copy_dir("./test_src", "./test_dst"))
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.copy_dir("./test_src", "./test_dst"))
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.copy_dir("./test_src", "./test_dst"))
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.path.isdir", return_value=True)
        realpath = mocker.patch(
            "os.path.realpath", side_effect=["/source", "/source/child"]
        )
        self.assertTrue(not f.copy_dir("./test_src", "./test_dst"))
        realpath.side_effect = ["/source", "/source"]
        self.assertTrue(not f.copy_dir("./test_src", "./test_src"))
        realpath.side_effect = ["/source", "/source/nested/child"]
        self.assertTrue(not f.copy_dir("./test_src", "./test_dst"))
        realpath.side_effect = ["/source", "/other"]
        self.assertTrue(f.copy_dir("./test_src", "./test_dst"))
        realpath.side_effect = ["/source", "/source.."]
        self.assertTrue(f.copy_dir("./test_src", "./test_dst"))

    def test_copy_file_to_dir_existing_target_dir_ok(self, tmp_path, mocker):
        # 目标目录已存在时，"先判断再创建"之间的窗口不应再抛 FileExistsError
        source = tmp_path / "a.txt"
        source.write_text("a", encoding="utf-8")
        target = tmp_path / "dst"
        target.mkdir()
        real_exists = os.path.exists
        mocker.patch(
            "os.path.exists",
            side_effect=lambda path: (
                False if str(path) == str(target) else real_exists(path)
            ),
        )
        self.assertTrue(f.copy_file_to_dir(str(source), str(target)))
        self.assertTrue((target / "a.txt").is_file())

    def test_move_file_to_dir_existing_target_dir_ok(self, tmp_path, mocker):
        source = tmp_path / "a.txt"
        source.write_text("a", encoding="utf-8")
        target = tmp_path / "dst"
        target.mkdir()
        real_exists = os.path.exists
        mocker.patch(
            "os.path.exists",
            side_effect=lambda path: (
                False if str(path) == str(target) else real_exists(path)
            ),
        )
        self.assertTrue(f.move_file_to_dir(str(source), str(target)))
        self.assertTrue((target / "a.txt").is_file())
        self.assertTrue(not source.exists())

    def test_move_dir_success(self, mocker):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.path.isdir", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("shutil.rmtree")
        mocker.patch("shutil.move")
        self.assertTrue(f.move_dir("./test_src", "./test_dst"))

    def test_move_dir_failed(self, mocker):
        mocker.patch("os.path.exists", return_value=False)
        self.assertTrue(not f.move_dir("./test_src", "./test_dst"))

        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.move_dir("./test_src", "./test_dst"))

    def test_copy_file_to_dir_success(self, mocker):
        mocker.patch("shutil.copy")
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.path.isfile", return_vale=True)
        self.assertTrue(f.copy_file_to_dir("./test_file", "./test_dst"))
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.path.exists", return_vale=False)
        mocker.patch("os.makedirs")
        self.assertTrue(f.copy_file_to_dir("./test_file", "./test_dst"))

    def test_copy_file_to_dir_failed(self, mocker):
        mocker.patch("shutil.copy")
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch("os.access", return_value=True)
        self.assertTrue(not f.copy_file_to_dir(self.test_file_path, "./test_dst"))
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.copy_file_to_dir(self.test_file_path, "./test_dst"))
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.copy_file_to_dir(self.test_file_path, "./test_dst"))
        mocker.patch("os.path.relpath")
        self.assertTrue(not f.copy_file_to_dir(self.test_file_path, "./test_dst"))

    def test_move_file_to_dir_success(self, mocker):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=True)
        mocker.patch("os.path.isfile", return_value=True)
        mocker.patch("shutil.move")
        self.assertTrue(f.move_file_to_dir("./test_file", "./test_dst"))

    def test_move_file_to_dir_failed(self, mocker):
        mocker.patch("os.path.exists", return_value=False)
        self.assertTrue(not f.move_file_to_dir("./test_file", "./test_dst"))

        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("os.access", return_value=False)
        self.assertTrue(not f.move_file_to_dir("./test_file", "./test_dst"))

    def test_write_file(self, mocker):
        mocker.patch("builtins.open")
        f.write_file(self.test_file_path, "test_info")

    def test_write_file_no_prepath(self, mocker):
        mocker.patch("builtins.open")
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch("common.FileOperate.create_dir", return_value=False)
        f.write_file(self.test_file_path, "test_info")

    def test_write_file_current_dir(self, tmp_path):
        cur_dir = os.getcwd()
        os.chdir(tmp_path)
        try:
            f.write_file("test_file", "test_info")
            self.assertTrue(os.path.isfile("test_file"))
            self.assertTrue(f.read_file("test_file") == "test_info")
        finally:
            os.chdir(cur_dir)

    def test_append_write_file_current_dir(self, tmp_path):
        cur_dir = os.getcwd()
        os.chdir(tmp_path)
        try:
            f.append_write_file("test_file", "test_info")
            f.append_write_file("test_file", "_append")
            self.assertTrue(os.path.isfile("test_file"))
            self.assertTrue(f.read_file("test_file") == "test_info_append")
        finally:
            os.chdir(cur_dir)

    def test_read_plain_file(self, mocker):
        mocker.patch("builtins.open")
        self.assertTrue(f.read_file(self.test_file_path))

    def test_read_ini_file(self, mocker):
        mocker.patch("configparser.ConfigParser")
        self.assertTrue(f.read_file("./test_file.ini"))

    def test_read_csv_file(self, mocker):
        mocker.patch("builtins.open")
        self.assertTrue(f.read_file("./test_file.csv") == [])

    def test_check_valid_dir(self):
        self.assertTrue(f.check_valid_dir(ut_root_path))

    def test_check_valid_dir_error(self):
        self.assertTrue(not f.check_valid_dir(os.path.join(ut_root_path, "abs")))

    def test_check_valid_error(self):
        self.assertTrue(not f.check_file(None))
        self.assertTrue(not f.check_dir(False))
        self.assertTrue(f.check_empty(""))
        self.assertTrue(not f.check_access(0))
        f.write_file(None, "test_info")
        self.assertTrue(not f.remove_file(""))

    def test_read_config_exec(self, mocker, caplog):
        temp_file = os.path.join(tempfile.gettempdir(), "test_config_table.csv")
        if os.path.exists(temp_file):
            os.remove(temp_file)
        mocker.patch.object(file_operate, "CONFIG_TABLE_FILE", temp_file)
        result = f().read_config()
        self.assertTrue(result == {})
        self.assertTrue("does not exist" in caplog.text)

        open(temp_file, "w", encoding="utf-8").close()
        self.assertTrue(f().read_config() == {})
        self.assertTrue("format or content is invalid" in caplog.text)

        with open(temp_file, "w", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(["Key", "cfg_get", "cfg_set", "cfg_restore"])
            writer.writerow(["Setting1", "get1,get2", "set1,set2", "restore1,restore2"])
            writer.writerow(["Setting2", "get3,get4", "set3"])
            writer.writerow(["Setting2", "get3,get4", "restore3"])

        with patch.object(f, "_read_config", side_effect=PermissionError):
            self.assertTrue(f().read_config() == {})
            self.assertTrue("Error: Permission denied for file" in caplog.text)

        self.assertTrue(f().read_config() == {})
        self.assertTrue("format or content is invalid" in caplog.text)
        os.remove(temp_file)

        mocker.patch.object(file_operate, "CONFIG_TABLE_FILE", temp_file)
        result = f().read_config()
        self.assertTrue(result == {})
        self.assertTrue("does not exist" in caplog.text)

        with open(temp_file, "w", encoding="utf-8") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(["Key", "cfg_get", "cfg_set", "cfg_restore"])
            writer.writerow(["Setting1", "get1,get2", "set1,set2", "restore1,restore2"])
            writer.writerow(["Setting2", "get3,get4", "set3"])
            writer.writerow(["Setting2", "get3,get4", "restore3"])
        os.chmod(temp_file, 0o111)  # nosec B103  # test asserts permission-mask behavior
        self.assertTrue(f().read_config() == {})
        self.assertTrue("Error: Permission denied for file" in caplog.text)
        os.chmod(temp_file, 0o644)  # nosec B103  # test asserts permission-mask behavior

        self.assertTrue(f().read_config() == {})
        self.assertTrue("format or content is invalid" in caplog.text)
        os.remove(temp_file)

    def test_read_config_reports_specific_format_errors(self, mocker, caplog):
        temp_file = os.path.join(tempfile.gettempdir(), "test_config_table_details.csv")
        mocker.patch.object(file_operate, "CONFIG_TABLE_FILE", temp_file)
        try:
            with open(temp_file, "w", encoding="utf-8", newline="") as csv_file:
                csv.writer(csv_file).writerow(["Key", "cfg_get", "cfg_set"])
            caplog.clear()
            self.assertTrue(f().read_config() == {})
            self.assertTrue("header is missing or incomplete" in caplog.text)

            with open(temp_file, "w", encoding="utf-8", newline="") as csv_file:
                writer = csv.writer(csv_file)
                writer.writerow(["Key", "cfg_get", "cfg_set", "cfg_restore"])
                writer.writerow(["Setting1", "get1", "set1"])
            caplog.clear()
            self.assertTrue(f().read_config() == {})
            self.assertTrue("row 2 is incomplete" in caplog.text)
        finally:
            if os.path.exists(temp_file):
                os.remove(temp_file)

    def test_read_config_strips_csv_value_whitespace(self, mocker):
        temp_file = os.path.join(tempfile.gettempdir(), "test_config_table_spaces.csv")
        with open(temp_file, "w", encoding="utf-8", newline="") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(["Key", " cfg_get ", " cfg_set ", " cfg_restore "])
            writer.writerow(
                [" Setting1 ", " get1, get2, ", " set1 ,set2 ", " restore1, restore2 "]
            )
        mocker.patch.object(file_operate, "CONFIG_TABLE_FILE", temp_file)
        try:
            self.assertTrue(
                f().read_config()
                == {
                    "Setting1": {
                        "cfg_get": ["get1", "get2"],
                        "cfg_set": ["set1", "set2"],
                        "cfg_restore": ["restore1", "restore2"],
                    }
                }
            )
        finally:
            os.remove(temp_file)

    def test_read_config_treats_empty_value_cells_as_empty_lists(self, mocker):
        temp_file = os.path.join(tempfile.gettempdir(), "test_config_table_empty.csv")
        with open(temp_file, "w", encoding="utf-8", newline="") as csv_file:
            writer = csv.writer(csv_file)
            writer.writerow(["Key", "cfg_get", "cfg_set", "cfg_restore"])
            writer.writerow(["Setting1", "", "   ", ",,"])
        mocker.patch.object(file_operate, "CONFIG_TABLE_FILE", temp_file)
        try:
            self.assertTrue(
                f().read_config()
                == {
                    "Setting1": {
                        "cfg_get": [],
                        "cfg_set": [],
                        "cfg_restore": [],
                    }
                }
            )
        finally:
            os.remove(temp_file)

    def test_append_write_file_failed(self, mocker, caplog):
        mocker.patch("os.path.exists", return_value=False)
        mocker.patch.object(f, "create_dir", return_value=False)
        self.assertTrue(f.append_write_file(self.test_file_path, "test_info") is False)
        self.assertTrue("failed in write file" in caplog.text)

    @pytest.mark.parametrize("file_path", [None, ""])
    def test_append_write_file_invalid_path(self, file_path):
        self.assertTrue(f.append_write_file(file_path, "test_info") is False)

    def test_write_file_open_failure_is_logged(self, mocker, caplog):
        # Disk full / read-only mount / permission denied raise OSError: without
        # the try/except they crashed the three asys_info dump points. The
        # failure must also reach the caller as False so task_out_collect can
        # report the collection as failed instead of silently succeeding.
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch(
            "builtins.open",
            side_effect=PermissionError("mock read-only mount"),
        )
        self.assertTrue(f.write_file(self.test_file_path, "test_info") is False)
        self.assertTrue(
            'Write file: "{}" failed'.format(self.test_file_path) in caplog.text
        )

    def test_append_write_file_open_failure_is_logged(self, mocker, caplog):
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch(
            "builtins.open",
            side_effect=OSError("mock disk full"),
        )
        self.assertTrue(f.append_write_file(self.test_file_path, "test_info") is False)
        self.assertTrue(
            'Append file: "{}" failed'.format(self.test_file_path) in caplog.text
        )

    def test_write_file_open_failure_returns_false(self, mocker):
        # Both write_file and append_write_file must return False when open
        # fails, so callers can branch on the failure signal.
        mocker.patch("os.path.exists", return_value=True)
        mocker.patch("builtins.open", side_effect=OSError(28, "No space left"))
        self.assertTrue(f.write_file(self.test_file_path, "test_info") is False)
        self.assertTrue(f.append_write_file(self.test_file_path, "test_info") is False)

    def test_write_file_returns_true_on_success(self, tmp_path):
        cur_dir = os.getcwd()
        os.chdir(tmp_path)
        try:
            self.assertTrue(f.write_file("test_file", "test_info") is True)
            self.assertTrue(f.append_write_file("test_file", "_append") is True)
            self.assertTrue(f.read_file("test_file") == "test_info_append")
        finally:
            os.chdir(cur_dir)

    @pytest.mark.parametrize("mode, res", [("m", True), ("c", True), ("b", False)])
    def test_collect_file_to_dir(self, mode, res, mocker, caplog):
        mocker.patch.object(f, "copy_file_to_dir", return_value=True)
        mocker.patch.object(f, "move_file_to_dir", return_value=True)
        mocker.patch.object(f, "move_dir", return_value=True)
        mocker.patch.object(f, "copy_dir", return_value=True)
        self.assertTrue(
            f.collect_file_to_dir(self.test_file_path, "./dst", mode) == res
        )
        self.assertTrue(f.collect_dir(self.test_file_path, "./dst", mode) == res)
