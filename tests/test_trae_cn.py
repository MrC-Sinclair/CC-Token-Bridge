import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scan_trae_cn import read_trae_usage_csv, scan_trae_credits


class TraeCreditTests(unittest.TestCase):
    def _write(self, path, lines):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_latest_balance_across_log_sessions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._write(root / "20261129T162925" / "window1" / "renderer.log", [
                "2026-11-29T16:29:39.971+08:00 [info] [ICubeUsageService] "
                "credits mutation refresh completed {\"generation\":0,\"remaining\":1370.22}",
                "2026-11-29T16:30:00.000+08:00 [info] [ICubeUsageService] "
                "credits mutation refresh completed {\"generation\":1,\"remaining\":\"invalid\"}",
            ])
            self._write(root / "20261202T120443" / "window1" / "renderer.log", [
                "2026-12-02T10:07:01.191+08:00 [info] [ICubeUsageService] "
                "credits mutation refresh completed {\"generation\":0,\"remaining\":2036.2}",
            ])
            usage = scan_trae_credits(root)
        self.assertEqual(usage["credits"], 2036.2)
        self.assertEqual(usage["kind"], "remaining")

    def test_missing_or_unrelated_logs_return_none(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._write(root / "20261202T120443" / "window1" / "renderer.log", [
                "2026-12-02T10:07:01.191+08:00 [info] unrelated message",
            ])
            self.assertIsNone(scan_trae_credits(root))
            self.assertIsNone(scan_trae_credits(root / "missing"))

    def test_usage_csv_prefers_consumed_credits_and_keeps_log_balance(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self._write(root / "20261202T120443" / "window1" / "renderer.log", [
                "2026-12-02T10:07:01.191+08:00 [info] [ICubeUsageService] "
                "credits mutation refresh completed {\"generation\":0,\"remaining\":2036.2}",
            ])
            csv_path = root / "usage.csv"
            with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["时间", "使用记录", "积分消耗", "模型名称", "积分消耗来源"])
                writer.writerow(["2026/12/02 14:43", "a", "3.26", "DeepSeek", "TRAE"])
                writer.writerow(["2026/12/01 10:00", "b", "1,234.50", "GLM", "TRAE"])
                writer.writerow(["2026/12/01 11:00", "c", "0", "GLM", "TRAE"])
                writer.writerow(["2026/12/01 12:00", "d", "", "GLM", "TRAE"])
            usage = scan_trae_credits(root, csv_path)
        self.assertEqual(usage["credits"], 1237.76)
        self.assertEqual(usage["records"], 2)
        self.assertEqual(usage["remaining"], 2036.2)
        self.assertEqual(usage["kind"], "used")
        self.assertEqual(usage["first_day"], "2026-12-01")
        self.assertEqual(usage["last_day"], "2026-12-02")
        self.assertEqual(usage["models"], 2)

    def test_usage_csv_requires_the_official_columns(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "usage.csv"
            path.write_text("时间,积分\n2026/12/02 14:43,1\n", encoding="utf-8-sig")
            with self.assertRaises(ValueError):
                read_trae_usage_csv(path)


if __name__ == "__main__":
    unittest.main()
