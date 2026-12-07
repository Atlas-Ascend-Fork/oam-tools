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
"""Installation must report a failed metadata update even if a later one succeeds."""

import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/package/oam_tools/scripts/opp_install.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not available")


@pytest.mark.parametrize("fail_mktemp", [True, False])
def test_install_info_failure_is_not_hidden_by_later_success(tmp_path, fail_mktemp):
    source = SCRIPT.read_text(encoding="utf-8")
    functions = source[
        source.index("_upsert_install_info_kv() {") : source.index(
            "\ncheckfileexist() {"
        )
    ]
    info = tmp_path / "ascend_install.info"
    info.write_text(
        "USERNAME=old\nUSERGROUP=old\nTYPE=old\nFEATURE=old\nPATH_KEY=old\nVERSION=old\n"
    )
    harness = (
        r"""
version_install_dir=.
_INSTALL_INFO_SUFFIX=ascend_install.info
KEY_INSTALLED_UNAME=USERNAME
KEY_INSTALLED_UGROUP=USERGROUP
KEY_INSTALLED_TYPE=TYPE
KEY_INSTALLED_FEATURE=FEATURE
KEY_INSTALLED_PATH=PATH_KEY
KEY_INSTALLED_VERSION=VERSION
KEY_INSTALLED_CHIP=CHIP
getrunpkginfo() { echo new; }
checkascendinfo() { :; }
logandprint() { :; }
"""
        + (
            'mktemp() { case "$1" in *.tmp.*.tmp.*) return 1;; *) command mktemp "$@";; esac; }\n'
            if fail_mktemp
            else ""
        )
        + functions
        + r"""
updateinstallinfos new new new new new new
exit $?
"""
    )
    result = subprocess.run(
        [BASH, "-c", harness], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    if fail_mktemp:
        assert result.returncode != 0, (
            "an earlier failed update must fail the overall operation"
        )
        assert "USERNAME=old" in info.read_text(encoding="utf-8")
        assert "CHIP=" not in info.read_text(encoding="utf-8")
    else:
        assert result.returncode == 0, result.stderr
        assert "USERNAME=new" in info.read_text(encoding="utf-8")
        assert "CHIP=new" in info.read_text(encoding="utf-8")
