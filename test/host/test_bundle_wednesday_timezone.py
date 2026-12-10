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
"""Exercise the production CMake date function without downloading bundles."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[2]
CMAKE = shutil.which("cmake")
pytestmark = pytest.mark.skipif(CMAKE is None, reason="CMake is required")


def _production_function(source, name):
    # Isolate the exact production function: including the whole file would
    # invoke the installer and access the network at module scope.
    match = re.search(
        rf"^function\({name} RESULT_VAR\).*?^endfunction\(\)",
        source,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"{name} not found in cmake/install_bundle.cmake"
    return match.group()


def _run_date_driver(tmp_path, calls, instant, tz):
    """Run production date functions in a throwaway cmake -P script at the
    given instant and return stdout, which carries CHOSEN=<date>."""
    driver = tmp_path / "date.cmake"
    driver.write_text(
        calls + '\nmessage(STATUS "CHOSEN=${chosen}")\n', encoding="utf-8"
    )
    moment = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    env = os.environ.copy()
    env["TZ"] = tz
    env["SOURCE_DATE_EPOCH"] = str(int(moment.timestamp()))
    result = subprocess.run(
        [CMAKE, "-P", str(driver)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _recent_wednesday(moment):
    return moment.date() - timedelta(days=(moment.weekday() - 2) % 7)


@pytest.mark.parametrize("tz", ["UTC0", "UTC-8", "UTC+7"])
@pytest.mark.parametrize(
    "instant",
    [
        "2026-10-21T12:00:00",
        "2026-10-21T20:00:00",
        "2026-10-22T00:00:00",
        "2026-10-21T03:00:00",
        "2026-10-26T01:00:00",
        "2027-01-01T00:00:00",
        "2028-02-29T12:00:00",
        "2026-10-08T12:00:00",
    ],
)
def test_recent_wednesday_uses_one_utc_calendar(tmp_path, instant, tz):
    source = (ROOT / "cmake/install_bundle.cmake").read_text(encoding="utf-8")
    calls = _production_function(source, "oam_recent_wednesday")
    calls += "\noam_recent_wednesday(chosen)\n"
    stdout = _run_date_driver(tmp_path, calls, instant, tz)
    moment = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    assert f"CHOSEN={_recent_wednesday(moment):%Y%m%d}" in stdout, stdout


@pytest.mark.parametrize("tz", ["UTC0", "UTC-8", "UTC+7"])
@pytest.mark.parametrize(
    "instant",
    [
        "2026-12-09T06:00:00",
        "2026-10-01T12:00:00",
        "2026-10-07T12:00:00",
        "2027-01-01T00:00:00",
        "2027-01-06T12:00:00",
        "2028-02-29T12:00:00",
        "2028-03-01T12:00:00",
    ],
)
def test_previous_wednesday_is_one_week_before_recent(tmp_path, instant, tz):
    source = (ROOT / "cmake/install_bundle.cmake").read_text(encoding="utf-8")
    calls = _production_function(source, "oam_recent_wednesday")
    calls += "\n" + _production_function(source, "oam_previous_wednesday")
    calls += "\noam_previous_wednesday(chosen)\n"
    stdout = _run_date_driver(tmp_path, calls, instant, tz)
    moment = datetime.fromisoformat(instant).replace(tzinfo=timezone.utc)
    previous = _recent_wednesday(moment) - timedelta(days=7)
    assert f"CHOSEN={previous:%Y%m%d}" in stdout, stdout


def test_weekly_fallback_targets_previous_week_only():
    # master only ever falls back from this week's bundle directory to last
    # week's, both computed from the calendar. A fixed historical directory
    # (20261028_newest) goes stale.
    source = (ROOT / "cmake/install_bundle.cmake").read_text(encoding="utf-8")
    assert "20261028_newest" not in source
    assert "OAM_BUNDLE_WEEKLY_FALLBACK_DIR" not in source
    master_block = re.search(
        r'if\(_bundle_branch STREQUAL "master"\)(.*?)\belse\(\)', source, re.DOTALL
    ).group(1)
    computed = re.findall(r"oam_(recent|previous)_wednesday\((\w+)\)", master_block)
    assert [kind for kind, _ in computed] == ["recent", "previous"]
    candidates = re.findall(
        r"\$\{OAM_BUNDLE_WEEKLY_BASE_URL\}/\$\{(\w+)\}_newest/\$\{_release_tar_name\}",
        master_block,
    )
    assert candidates == [var for _, var in computed]
    # 候选地址只有这两个：块内再出现任何 _newest/ 目录都算多余的回退目标。
    assert master_block.count("_newest/") == len(candidates)
