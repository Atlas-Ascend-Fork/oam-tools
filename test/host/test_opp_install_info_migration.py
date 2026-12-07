# Copyright (c) 2026 Huawei Technologies Co., Ltd.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# http://www.apache.org/licenses/LICENSE-2.0

"""Legacy installation info migration must not duplicate current keys."""

import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts/package/oam_tools/scripts"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash is not available")


@pytest.mark.parametrize("script", ["opp_install.sh", "opp_upgrade.sh", "install.sh"])
def test_migration_is_idempotent_and_preserves_current_values(tmp_path, script):
    source = (SCRIPTS / script).read_text(encoding="utf-8")
    common = (SCRIPTS / "oam_common.sh").read_text(encoding="utf-8")
    migration = common[
        common.index("migrate_install_info() {") : common.index(
            "\n\nif [", common.index("migrate_install_info() {")
        )
    ]
    function = source[
        source.index("checkascendinfo() {") : source.index(
            "\n# keys of infos in ascend_install.info"
        )
    ]
    info = tmp_path / "ascend_install.info"
    info.write_text(
        "Opp_Install_Type=run\nOAM_TOOLS_INSTALL_TYPE=full\n"
        "OAM_TOOLS_INSTALL_TYPE=run\nUserName=old\nUSERNAME=current\nUSERNAME=stale\n"
        "UserGroup=group\nOpp_Install_path_Param=/old/path\n"
        "Opp_Install_Path_Param=/param\nOpp_Version=1.2\n",
        encoding="utf-8",
    )
    harness = (
        "version_install_dir=.\ninstall_version_dir=.\ntarget_dir=.\n_INSTALL_INFO_SUFFIX=ascend_install.info\n"
        "upper_ops_base_platform=OAM_TOOLS\nupper_opp_platform=OAM_TOOLS\n"
        + migration
        + "\n"
        + function
        + "\ncheckascendinfo\ncheckascendinfo\n"
    )
    result = subprocess.run(
        [BASH, "-c", harness], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    lines = info.read_text(encoding="utf-8").splitlines()
    assert [line for line in lines if line.startswith("OAM_TOOLS_INSTALL_TYPE=")] == [
        "OAM_TOOLS_INSTALL_TYPE=full"
    ]
    assert [line for line in lines if line.startswith("USERNAME=")] == [
        "USERNAME=current"
    ]
    assert [line for line in lines if line.startswith("OAM_TOOLS_VERSION=")] == [
        "OAM_TOOLS_VERSION=1.2"
    ]
    assert "USERGROUP=group" in lines
    assert "OAM_TOOLS_INSTALL_PATH_VAL=/old/path" in lines
    assert "OAM_TOOLS_INSTALL_PATH_PARAM=/param" in lines


def test_failed_staging_keeps_existing_info(tmp_path):
    common = (SCRIPTS / "oam_common.sh").read_text(encoding="utf-8")
    start = common.index("migrate_install_info() {")
    migration = common[start : common.index("\n\nif [", start)]
    info = tmp_path / "ascend_install.info"
    original = "OAM_TOOLS_INSTALL_TYPE=full\nOAM_TOOLS_INSTALL_TYPE=run\n"
    info.write_text(original, encoding="utf-8")
    harness = (
        migration
        + "\nmktemp() { return 1; }\nmigrate_install_info ascend_install.info OAM_TOOLS\n"
    )
    result = subprocess.run(
        [BASH, "-c", harness], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    assert result.returncode != 0
    assert info.read_text(encoding="utf-8") == original
