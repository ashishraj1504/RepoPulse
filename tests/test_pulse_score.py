import unittest

from analyzer import pulse_score


class TestPulseScore(unittest.TestCase):
    def test_validated_weights_and_formula(self):
        findings = [
            {"category": "Complexity", "severity": "critical", "file": "a.py", "line": 1, "function": "f1"},
            {"category": "Structure", "severity": "warning", "file": "a.py", "line": None},
            {"category": "Dependencies", "severity": "info", "file": "a.py", "line": None},
        ]
        # 1000 lines => size_factor = 2.0; raw_penalty = 15 + 3 + 0.5 = 18.5; penalty = round(9.25) = 9
        res = pulse_score.calculate(findings, total_files=1, total_lines=1000)
        self.assertTrue(res.available)
        self.assertEqual(res.breakdown["raw_penalty"], 18.5)
        self.assertEqual(res.penalty, 9)
        self.assertEqual(res.pulse_score, 91)
        self.assertEqual(res.label, "Healthy")

    def test_overlapping_function_findings_not_double_counted(self):
        findings = [
            {"category": "Complexity", "severity": "warning", "file": "x.py", "line": 10, "function": "fn"},
            {"category": "Complexity", "severity": "critical", "file": "x.py", "line": 10, "function": "fn"},
            {"category": "Complexity", "severity": "info", "file": "x.py", "line": 10, "function": "fn"},
        ]
        res = pulse_score.calculate(findings, total_files=1, total_lines=1000)
        self.assertEqual(res.breakdown["critical_count"], 1)
        self.assertEqual(res.breakdown["warning_count"], 0)
        self.assertEqual(res.breakdown["info_count"], 0)
        self.assertEqual(res.breakdown["raw_penalty"], 15)

        gains = pulse_score.estimate_score_gains(findings, total_files=1, total_lines=1000)
        self.assertEqual(gains, [0.0, 7.5, 0.0])


if __name__ == "__main__":
    unittest.main()
