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
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from artifact_contract import read_artifact, write_artifact
from run_pipeline import HTML_RULES, REPORT_INCIDENT_LIMIT, _report_incident


class DiagnosisHandoffTests(unittest.TestCase):
    def test_long_incident_keeps_symptom_and_trailing_error_code(self):
        timestamp = "2026-10-18-10:00:00.000001"
        message = "HBM allocation failed " + "x" * 110 + " EL0004"
        first = {"text": timestamp + " [ERROR] " + message, "timestamp": timestamp}
        incident = _report_incident(first)
        self.assertEqual(len(incident), REPORT_INCIDENT_LIMIT)
        self.assertTrue(incident.startswith("HBM allocation failed"))
        self.assertTrue(incident.endswith("EL0004"))

    def test_incident_limit_matches_documentation_and_keeps_middle_code(self):
        rules = HTML_RULES.read_text(encoding="utf-8")
        self.assertIn(f"超过 {REPORT_INCIDENT_LIMIT} 个字符", rules)
        message = "通信超时" * 30 + " EI0002 " + "x" * 120
        incident = _report_incident({"text": message})
        self.assertEqual(len(incident), REPORT_INCIDENT_LIMIT)
        self.assertIn("EI0002", incident)

    def test_incident_keeps_embedded_timestamp_context(self):
        message = "communication timeout since 10:02:03.500 on rank 1"
        first = {"text": message, "timestamp": "10:02:03.500"}
        self.assertEqual(_report_incident(first), message)

    def test_evidence_draft_requires_analysis_before_scoring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "fault.log"
            source.write_text("[ERROR] RUNTIME(7,app):2026-10-18-10:00:00.000001 "
                              "device_id=0 HBM allocation failed requested=8GB available=2GB\n")
            plan = root / "plan.json"
            plan.write_text(json.dumps({"input": {"path": str(source)}}))
            state_dir = root / "state"
            command = [sys.executable, str(SCRIPTS / "run_pipeline.py"),
                       "--plan", str(plan), "--state-dir", str(state_dir)]
            result = subprocess.run(command, capture_output=True, text=True)
            state = json.loads((state_dir / "state.json").read_text())
            self.assertEqual(state["stages"]["diagnose"]["status"], "blocked", result.stdout)
            self.assertEqual(state["stages"]["confidence"]["status"], "pending")
            artifact_path = state_dir / "artifacts" / "diagnosis.md"
            artifact, body = read_artifact(artifact_path)
            self.assertEqual(artifact["result"]["analysis_status"], "draft")
            self.assertTrue(artifact["result"]["first_error"])

            # An agent can finish a bounded conclusion without inventing a cause.
            artifact["status"] = "success"
            artifact["result"]["analysis_status"] = "reviewed"
            artifact["result"]["root_cause"]["description"] = (
                "The 8GB allocation exceeds the reported 2GB available; "
                "the memory consumer is not identified in this log.")
            artifact["result"]["root_cause"]["status"] = "hypothesis"
            artifact["result"]["recommendations"] = [{
                "action": "Reduce the allocation below the available capacity and verify the same workload.",
                "status": "recommended", "expected_impact": "Avoid allocation failure",
                "evidence": ["fault.log:1"],
            }]
            write_artifact(artifact_path, artifact, body)
            resumed = subprocess.run(command + ["--resume"], capture_output=True, text=True)
            self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
            state = json.loads((state_dir / "state.json").read_text())
            self.assertEqual(state["stages"]["report"]["status"], "success")
            report, _ = read_artifact(state_dir / "artifacts" / "report.md")
            self.assertEqual(report["result"]["recommendations"][0]["action"],
                             artifact["result"]["recommendations"][0]["action"])
            self.assert_report_content(report, source)

    def assert_report_content(self, report, source):
        outputs = {item["kind"]: Path(item["path"]) for item in report["outputs"]}
        data = json.loads(outputs["report_data"].read_text())
        self.assertIn("hypothesis", data["notices"]["caution"]["detail"])
        self.assertEqual(data["critical_log"], source.read_text().strip())
        self.assertNotIn("[ERROR]", data["overview"]["problem"])
        self.assertIn("HBM", data["overview"]["problem"])
        self.assertNotIn("[ERROR]", data["overview"]["incident"]["value"])
        self.assertIn("HBM", data["overview"]["incident"]["value"])
        self.assertEqual(data["diagnosis"]["facts"][3]["label"], "用户可做")
        self.assertEqual(len(data["remedies"]), 1)
        self.assertEqual(data["remedies"][0]["owner"], "用户方")
        html = outputs["diagnostic_html"].read_text()
        self.assertIn('<mark>HBM</mark>', html)
        self.assertEqual(html.count('class="remedy-row"'), 1)
        self.assertNotIn("无其他已支持方案", html)


if __name__ == "__main__":
    unittest.main()
