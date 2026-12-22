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
"""Host-side coverage for LocalSocket key length checks.

Create/Connect used to reject only an empty key, then pass
offsetof(sockaddr_un, sun_path) + 1 + key.size() to bind/connect even when
strcpy_s had already failed. This test compiles the production header with
g++ and does not need the full msprof collector build. Create/Connect behaviour
for oversized keys (no unlink, no bind/connect, bounded addrLen) is covered by
test/ut/msprof/common/test/local_socket_utest.cpp.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HEADER = ROOT / "src/msprof/collector/dvvp/common/socket/local_socket_key.h"
INCLUDE = ROOT / "src/msprof/collector/dvvp/common/socket"

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not shutil.which("g++"),
    reason="Linux g++ is required",
)

_DRIVER = textwrap.dedent(
    r"""
    #include "local_socket_key.h"
    #include <iostream>
    #include <string>
    #include <sys/un.h>

    using analysis::dvvp::common::socket::IsLocalSocketKeyAllowed;

    int main(int argc, char* argv[])
    {
        if (argc == 2 && std::string(argv[1]) == "sun-path") {
            std::cout << sizeof(sockaddr_un::sun_path) << std::endl;
            return 0;
        }
        if (argc == 3 && std::string(argv[1]) == "check") {
            const std::string key(argv[2]);
            std::cout << (IsLocalSocketKeyAllowed(key) ? "1" : "0") << "\t" << key.size() << std::endl;
            return IsLocalSocketKeyAllowed(key) ? 0 : 1;
        }
        if (argc == 4 && std::string(argv[1]) == "check-len") {
            const std::string key(static_cast<size_t>(std::stoul(argv[2])), argv[3][0]);
            std::cout << (IsLocalSocketKeyAllowed(key) ? "1" : "0") << "\t" << key.size() << std::endl;
            return IsLocalSocketKeyAllowed(key) ? 0 : 1;
        }
        return 2;
    }
    """
).lstrip()


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    assert HEADER.is_file(), HEADER
    work = tmp_path_factory.mktemp("local-socket-key")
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


def _run(driver, *args):
    return subprocess.run(
        [str(driver), *args], check=False, capture_output=True, text=True
    )


def test_sun_path_size_is_at_least_one(driver):
    proc = _run(driver, "sun-path")
    assert proc.returncode == 0, proc.stderr
    assert int(proc.stdout.strip()) >= 1


def test_empty_key_is_rejected(driver):
    proc = _run(driver, "check", "")
    assert proc.returncode == 1
    assert proc.stdout.strip() == "0\t0"


def test_normal_path_is_allowed(driver):
    key = "/home/msprof.sock"
    proc = _run(driver, "check", key)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == f"1\t{len(key)}"


def test_key_just_under_sun_path_is_allowed(driver):
    sun = int(_run(driver, "sun-path").stdout.strip())
    proc = _run(driver, "check-len", str(sun - 1), "a")
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == f"1\t{sun - 1}"


def test_key_equal_to_sun_path_is_rejected(driver):
    sun = int(_run(driver, "sun-path").stdout.strip())
    proc = _run(driver, "check-len", str(sun), "a")
    assert proc.returncode == 1
    assert proc.stdout.strip() == f"0\t{sun}"


def test_key_longer_than_sun_path_is_rejected(driver):
    sun = int(_run(driver, "sun-path").stdout.strip())
    proc = _run(driver, "check-len", str(sun + 32), "a")
    assert proc.returncode == 1
    assert proc.stdout.strip() == f"0\t{sun + 32}"
