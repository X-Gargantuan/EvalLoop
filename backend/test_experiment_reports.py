"""Markdown report serving and rendering contracts, without model calls."""
import tempfile
import unittest
from pathlib import Path

from experiment_reports import load_report, render_markdown, report_file


class ExperimentReportsTests(unittest.TestCase):
    def test_missing_report_has_explicit_empty_state(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            report=load_report(root,"example")
            self.assertFalse(report["available"])
            self.assertIsNone(report_file(root))
            self.assertTrue(report["local_path"].endswith(str(Path("analysis")/"report.md")))

    def test_utf8_source_rendering_and_download_links(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);(root/"analysis").mkdir()
            source="# 实验报告\n\n## 逐题分析\n\n|题目|原因|\n|---|---|\n|3|**口径**|\n\n### 题目 3\n\n[评分](/experiments/example?case=3)\n\n```text\n1 + 2\n```\n"
            (root/"analysis/report.md").write_text(source,encoding="utf-8-sig",newline="\n")
            report=load_report(root,"example")
            self.assertTrue(report["available"])
            self.assertEqual(report["markdown"],source)
            self.assertEqual(report["title"],"实验报告")
            self.assertIn("<table>",report["html"])
            self.assertIn("<strong>口径</strong>",report["html"])
            self.assertIn('id="report-heading-2"',report["html"])
            self.assertEqual(len(report["headings"]),3)
            self.assertEqual(report["online_url"],"/experiments/example?tab=report")
            self.assertTrue(report["download_url"].endswith("?download=true"))
            old=report["fingerprint"]
            (root/"analysis/report.md").write_text(source+"\n更新",encoding="utf-8")
            self.assertNotEqual(load_report(root,"example")["fingerprint"],old)

    def test_raw_html_and_script_links_cannot_execute(self):
        report=render_markdown('# 标题\n\n<script>alert(1)</script>\n\n[x](javascript:alert(1))\n\n![remote](https://example.com/tracker.png)')
        self.assertNotIn("<script>",report["html"])
        self.assertNotIn('href="javascript:',report["html"])
        self.assertNotIn("<img",report["html"])
        self.assertIn("&lt;script&gt;",report["html"])


if __name__=="__main__":unittest.main()
