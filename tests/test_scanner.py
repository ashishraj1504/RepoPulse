import tempfile
import unittest
from pathlib import Path

from analyzer.scanner import _is_ignored_file, scan_repository


class TestScannerExclusions(unittest.TestCase):
    def test_ignores_minified_files_and_lockfiles(self):
        for name in (
            "bundle.min.js",
            "Vendor.MIN.JS",
            "styles.min.css",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "poetry.lock",
        ):
            self.assertTrue(_is_ignored_file(name), f"Expected {name} to be ignored")

        for normal in (
            "app.js",
            "admin.js",
            "min.js",
            "minimize.js",
            "styles.css",
            "main.py",
            "lockfile_helper.py",
        ):
            self.assertFalse(_is_ignored_file(normal), f"Expected {normal} NOT to be ignored")

    def test_scan_repository_skips_excluded_files_and_keeps_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "node_modules").mkdir()

            (root / "src" / "app.js").write_text("function ok() { return 1; }\n", encoding="utf-8")
            (root / "src" / "admin.js").write_text("function admin() { return 2; }\n", encoding="utf-8")
            (root / "src" / "vendor.min.js").write_text("!function(){console.log(1)}();\n", encoding="utf-8")
            (root / "src" / "theme.min.css").write_text("body{margin:0}\n", encoding="utf-8")
            (root / "package-lock.json").write_text('{"lockfileVersion": 3}\n', encoding="utf-8")
            (root / "yarn.lock").write_text("# yarn lockfile v1\n", encoding="utf-8")
            (root / "pnpm-lock.yaml").write_text("lockfileVersion: '9.0'\n", encoding="utf-8")
            (root / "node_modules" / "dep.js").write_text("function ignored() {}\n", encoding="utf-8")

            res = scan_repository(str(root))
            self.assertTrue(res.valid)
            rel_paths = sorted(f.rel_path for f in res.files)
            self.assertEqual(rel_paths, ["src/admin.js", "src/app.js"])
            self.assertEqual(res.total_files, 2)


if __name__ == "__main__":
    unittest.main()
