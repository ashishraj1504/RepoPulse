import unittest

from analyzer import benchmark
from analyzer.main import run_analysis


class TestBenchmark(unittest.TestCase):
    def test_benchmark_includes_clean_fixtures_with_zero_false_positives(self):
        res = benchmark.run_benchmark()
        self.assertTrue(res["available"])
        self.assertEqual(res["expected_count"], 10)
        self.assertEqual(res["clean_count"], 4)
        self.assertEqual(res["cases"], 14)
        self.assertEqual(res["true_positives"], 10)
        self.assertEqual(res["true_negatives"], 4)
        self.assertEqual(res["false_positives"], 0)
        self.assertEqual(res["false_negatives"], 0)
        self.assertEqual(res["precision"], 1.0)
        self.assertEqual(res["recall"], 1.0)
        self.assertEqual(res["f1"], 1.0)
        self.assertTrue(all(c["passed"] for c in res["clean_checks"]))

    def test_clean_fixture_files_generate_no_findings(self):
        scan = run_analysis(str(benchmark.FIXTURES_DIR))
        clean_files = {c.file for c in benchmark.CLEAN_FIXTURES}
        clean_findings = [f for f in scan["findings"] if f.get("file") in clean_files]
        self.assertEqual(clean_findings, [])

    def test_false_positive_on_clean_fixture_lowers_precision(self):
        scan = run_analysis(str(benchmark.FIXTURES_DIR))
        findings = list(scan["findings"])
        findings.append({
            "id": "F9999",
            "title": "Deep nesting in classifyScore()",
            "category": "Complexity",
            "severity": "warning",
            "file": "clean_script.js",
            "line": 10,
        })
        evaluated = benchmark._evaluate_findings(findings, benchmark.FIXTURES_DIR, 0.01)
        self.assertEqual(evaluated["true_positives"], 10)
        self.assertEqual(evaluated["false_positives"], 1)
        self.assertEqual(evaluated["true_negatives"], 3)
        self.assertAlmostEqual(evaluated["precision"], round(10 / 11, 3))
        failed = [c for c in evaluated["clean_checks"] if not c["passed"]]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["file"], "clean_script.js")


if __name__ == "__main__":
    unittest.main()
