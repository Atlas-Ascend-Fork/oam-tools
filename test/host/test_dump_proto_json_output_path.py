# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Host-side coverage for dump_proto JSON output path splitting.

msaicerr SaveToFile used to pass a bare file name or an empty string to
realpath when the output path had no slash or lived under /. This test
compiles the production header with g++ and checks the path helper plus a
relative-name write, without the protobuf parser or CANN packages.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEADER = ROOT / "src/msaicerr/proto_parse/dump_proto_output_path.h"
INCLUDE = ROOT / "src/msaicerr/proto_parse"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("g++"),
    reason="Linux g++ is required",
)

_DRIVER = textwrap.dedent(
    r"""
    #include "dump_proto_output_path.h"
    #include <cstdlib>
    #include <cstring>
    #include <fstream>
    #include <iostream>
    #include <string>

    static int32_t SaveLikeProduction(const std::string& jsonData, const std::string& path)
    {
        std::string directory;
        std::string filename;
        if (!SplitDumpOutputPath(path, directory, filename)) {
            std::cerr << "Failed to split output path, path:" << path << std::endl;
            return -1;
        }
        char* canonicalPath = realpath(directory.c_str(), nullptr);
        if (canonicalPath == nullptr) {
            std::cerr << "Failed to get canonical path, " << strerror(errno) << std::endl;
            return -1;
        }
        std::string jsonPath = JoinCanonicalOutputPath(canonicalPath, filename);
        free(canonicalPath);
        std::ofstream jsonFile(jsonPath);
        if (!jsonFile.is_open()) {
            std::cerr << "Failed to open json file, path:" << path << std::endl;
            return -1;
        }
        jsonFile << jsonData;
        jsonFile.close();
        std::cout << jsonPath << std::endl;
        return 0;
    }

    int main(int argc, char* argv[])
    {
        if (argc < 2) {
            return 2;
        }
        const std::string cmd = argv[1];
        if (cmd == "split" && argc == 3) {
            std::string directory;
            std::string filename;
            const bool ok = SplitDumpOutputPath(argv[2], directory, filename);
            std::cout << (ok ? "1" : "0") << "\t" << directory << "\t" << filename << std::endl;
            return ok ? 0 : 1;
        }
        if (cmd == "join" && argc == 4) {
            std::cout << JoinCanonicalOutputPath(argv[2], argv[3]) << std::endl;
            return 0;
        }
        if (cmd == "save" && argc == 3) {
            return SaveLikeProduction("{\"ok\":true}", argv[2]) == 0 ? 0 : 1;
        }
        return 2;
    }
    """
).lstrip()


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    assert HEADER.is_file(), HEADER
    work = tmp_path_factory.mktemp("dump-proto-path")
    src = work / "driver.cpp"
    bin_path = work / "driver"
    src.write_text(_DRIVER, encoding="utf-8")
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{INCLUDE}",
            str(src),
            "-o",
            str(bin_path),
        ],
        check=True,
        cwd=work,
    )
    return bin_path


def _run(driver, *args, cwd=None):
    return subprocess.run(
        [str(driver), *args],
        check=False,
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def test_split_bare_filename_uses_current_directory(driver):
    proc = _run(driver, "split", "out.json")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "1\t.\tout.json"


def test_split_root_directory_file_keeps_slash(driver):
    proc = _run(driver, "split", "/result.json")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "1\t/\tresult.json"


def test_split_normal_absolute_path(driver):
    proc = _run(driver, "split", "/home/foo/bar.json")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "1\t/home/foo\tbar.json"


def test_join_root_directory_does_not_double_slash(driver):
    proc = _run(driver, "join", "/", "result.json")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "/result.json"


def test_save_bare_filename_writes_in_current_directory(driver, tmp_path):
    proc = _run(driver, "save", "out.json", cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    written = tmp_path / "out.json"
    assert written.is_file()
    assert written.read_text(encoding="utf-8") == '{"ok":true}'
    assert Path(proc.stdout.strip()) == written.resolve()
    assert "Failed to get canonical path" not in proc.stderr
