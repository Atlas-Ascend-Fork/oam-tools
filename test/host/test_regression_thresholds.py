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

"""Exercise regression_check argument validation before loading any reports."""

from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = (
    ROOT / "skills/cann-perf-breakdown/1-perf-breakdown/scripts/regression_check.py"
)


class RegressionThresholdTest(unittest.TestCase):
    def test_invalid_threshold_reports_value_and_range(self):
        for flag in ("--l5", "--l6"):
            for value in ("nan", "inf", "-inf", "-0.1", "1.01"):
                with self.subTest(flag=flag, value=value):
                    result = subprocess.run(
                        [
                            sys.executable,
                            str(SCRIPT),
                            "--new",
                            "unused.json",
                            f"{flag}={value}",
                        ],
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 2)
                    self.assertFalse(result.stdout)
                    message = result.stderr.splitlines()[-1]
                    self.assertIn(flag, message)
                    self.assertIn("[0, 1]", message)
                    self.assertIn(f"got {value}", message)


if __name__ == "__main__":
    unittest.main()
