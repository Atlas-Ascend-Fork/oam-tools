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

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_html_report", ROOT / "scripts" / "build_html_report.py"
)
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)


class ReportPresentationTest(unittest.TestCase):
    def setUp(self):
        source = ROOT / "template" / "index.html"
        self.template = source.read_text(encoding="utf-8")
        self.data = builder.load_embedded_report_data(self.template, source)

    def render(self):
        return builder.render_report_data(self.template, self.data)

    def test_keywords_are_near_the_summary_and_preserve_log(self):
        log = "EI0002 HCCL AllReduce timeout device_id=0 rank=2 HCCL <unknown>&"
        self.data["critical_log"] = log
        self.data["overview"]["incident"]["value"] = "hccl timeout"
        report = self.render()
        overview = report.split('id="overview-title"')[1]
        summary = overview.split('class="summary-strip"')[0]
        self.assertEqual(summary.count("<mark>"), 6)
        for word in ("EI0002", "HCCL", "AllReduce", "timeout", "device_id=0", "rank=2"):
            self.assertIn(f"<mark>{word}</mark>", summary)
        self.assertIn("rank=2 HCCL &lt;unknown&gt;&amp;</pre>", report)

    def test_keywords_are_bounded_and_escaped(self):
        self.data["overview"]["keywords"] = [
            " ",
            "未提供",
            "<op>&",
            " Foo ",
            "foo",
            "x" * 100,
            "a",
            "b",
            "c",
            "d",
            "e",
        ]
        report = self.render()
        self.assertEqual(report.count("<mark>"), 6)
        self.assertIn("<mark>&lt;op&gt;&amp;</mark>", report)
        self.assertIn("<mark>Foo</mark>", report)
        self.assertNotIn("<mark>foo</mark>", report)
        self.assertNotIn("x" * 100, report)

    def test_error_code_survives_a_busy_log_prefix(self):
        self.data["overview"].pop("keywords", None)
        self.data["critical_log"] = (
            "RUNTIME device=0 stream=2 task=1 rank=3 AllReduce HCCL timeout EI0002"
        )
        report = self.render()
        self.assertEqual(report.count("<mark>"), 6)
        self.assertIn("<mark>EI0002</mark>", report)

    def test_long_timeline_is_folded_without_dropping_events(self):
        self.data["timeline"] *= 7
        report = self.render()
        self.assertIn('<details class="first-evidence">', report)
        self.assertEqual(report.count("data-timeline-status="), 7)

    def test_evidence_folds_only_above_the_limits(self):
        self.data["timeline"] *= 6
        self.data["critical_log"] = "字" * 600
        self.assertIn('<details class="first-evidence" open>', self.render())
        self.data["critical_log"] += "尾"
        report = self.render()
        self.assertIn('<details class="first-evidence">', report)
        self.assertIn(self.data["critical_log"], report)

    def test_empty_report_and_layer_controls(self):
        self.data["remedies"] = []
        report = self.render()
        self.assertNotIn("<mark>", report)
        self.assertNotIn('class="remedy-row"', report)
        self.assertIn("暂无", report)
        for page in (self.template, report):
            self.assertEqual(page.count('<details class="layer '), 3)
            self.assertEqual(page.count('<summary class="layer-heading">'), 3)
            self.assertNotIn("客户", page)

    def test_missing_or_duplicate_keyword_marker_is_rejected(self):
        marker = "<!-- REPORT_KEYWORDS -->"
        original = self.template
        for replacement in ("", marker * 2):
            self.template = original.replace(marker, replacement)
            with self.assertRaisesRegex(builder.ReportBuildError, "REPORT_KEYWORDS"):
                self.render()

    def test_remedy_markers_cannot_be_missing_reversed_or_truncated(self):
        start = "<!-- REPORT_REMEDIES_START -->"
        end = "<!-- REPORT_REMEDIES_END -->"
        row = "<!-- REPORT_REMEDY -->"
        original = self.template
        for template in (
            original.replace(start, ""),
            original.replace(end, ""),
            original.replace(row, ""),
            original.replace(end, "").replace(start, end + start),
            original.partition(end)[0] + end,
        ):
            with self.assertRaisesRegex(builder.ReportBuildError, "REPORT_REMED"):
                builder.select_remedy_rows(template, 0)

    def test_keyword_validation_precedes_placeholder_replacement(self):
        del self.data["report"]["title"]
        self.data["overview"]["keywords"] = list("abcdef") + [42]
        with self.assertRaisesRegex(builder.ReportBuildError, r"keywords\[6\]"):
            self.render()

    def test_keywords_do_not_expand_template_placeholders(self):
        self.data["overview"]["keywords"] = ["{{report.title}}"]
        self.assertIn("<mark>{{report.title}}</mark>", self.render())

    def test_legacy_user_labels_and_owners_do_not_change_log(self):
        self.data["diagnosis"]["detail"] = "客户可复查"
        self.data["notices"]["caution"]["detail"] = "客户请确认版本"
        self.data["critical_log"] = "客户现场原文"
        self.data["diagnosis"]["facts"][3] = {"label": "客户动作", "value": "复查日志"}
        self.data["remedies"][0].update(
            owner="客户方", owner_detail="客户方配合", action="客户检查客户端"
        )
        report = self.render()
        self.assertIn('id="critical-log">客户现场原文</pre>', report)
        self.assertIn("用户检查客户端", report)
        self.assertIn("用户可复查", report)
        self.assertIn("用户请确认版本", report)
        self.assertNotIn("客户方", report)
        self.assertIn("用户可做", report)
        self.assertIn("复查日志", report)
        self.assertIn("用户方配合", report)

    def test_unknown_owner_is_rejected(self):
        self.data["remedies"][0]["owner"] = "任意角色"
        with self.assertRaisesRegex(builder.ReportBuildError, r"remedies\.0\.owner"):
            self.render()

    def test_legacy_narrative_uses_user_wording_but_preserves_evidence(self):
        self.data["overview"]["problem"] = "客户应用触发超时"
        self.data["overview"]["impact"]["value"] = "客户业务中断"
        self.data["evidence_chain"][0]["detail"] = "客户侧配置异常"
        architecture = self.data["architecture"]
        architecture["hardware_note"] = "客户现场硬件状态未确认"
        architecture["layers"][0]["caption"] = "客户应用与客户端"
        self.data["critical_log"] = "客户现场原文"
        report = self.render()
        self.assertIn("用户应用触发超时", report)
        self.assertIn("用户业务中断", report)
        self.assertIn("用户侧配置异常", report)
        self.assertIn("用户现场硬件状态未确认", report)
        self.assertIn("用户应用与客户端", report)
        self.assertIn('id="critical-log">客户现场原文</pre>', report)
        self.assertEqual(report.count("客户"), 2)

    def test_invalid_keyword_reports_index_and_type(self):
        self.data["overview"]["keywords"] = ["HBM", 42]
        with self.assertRaisesRegex(builder.ReportBuildError, r"keywords\[1\].*int"):
            self.render()

    def test_too_many_remedies_are_rejected(self):
        self.data["remedies"] *= 2
        with self.assertRaisesRegex(builder.ReportBuildError, "8 entries.*0 to 4"):
            self.render()
