import unittest

from analyzer import complexity
from analyzer.benchmark import run_benchmark
from analyzer.scanner import ScannedFile


def _make_py(rel_path: str, source: str) -> ScannedFile:
    lines = source.splitlines()
    return ScannedFile(
        abs_path=rel_path,
        rel_path=rel_path,
        ext=".py",
        language="Python",
        size_bytes=len(source),
        line_count=len(lines),
        lines=lines,
    )


class TestPythonNestedFunctions(unittest.TestCase):
    def test_outer_excludes_inner_lines_nesting_and_branches(self):
        inner_body = "\n".join(f"            x_{i} = {i}" for i in range(62))
        source = (
            "def outer(flag):\n"
            "    if flag:\n"
            "        def inner(a, b):\n"
            "            if a:\n"
            "                if b:\n"
            "                    if a > 0:\n"
            "                        if b > 0:\n"
            "                            if a != b:\n"
            "                                pass\n"
            f"{inner_body}\n"
            "            return a\n"
            "    return inner\n"
        )
        file = _make_py("nested.py", source)
        result = complexity.analyze([file])
        by_name = {fn.name: fn for fn in result.functions}

        self.assertIn("outer", by_name)
        self.assertIn("inner", by_name)

        outer = by_name["outer"]
        inner = by_name["inner"]

        self.assertEqual(outer.line_count, 3)
        self.assertEqual(outer.max_nesting, 1)
        self.assertEqual(outer.cyclomatic, 2)

        self.assertGreater(inner.line_count, complexity.MAX_FUNCTION_LINES)
        self.assertEqual(inner.max_nesting, 5)
        self.assertEqual(inner.cyclomatic, 6)

        flagged = [f["function"] for f in result.findings]
        self.assertEqual(flagged, ["inner"])

    def test_three_level_nested_and_decorated_functions(self):
        innermost_lines = "\n".join(f"            v_{i} = {i}" for i in range(12))
        source = (
            "async def outer():\n"
            "    def middle():\n"
            "        def wrapper(fn):\n"
            "            return fn\n"
            "        @wrapper\n"
            "        def inner():\n"
            f"{innermost_lines}\n"
            "            return 1\n"
            "        return inner\n"
            "    return middle\n"
        )
        file = _make_py("multi_nested.py", source)
        fns = {fn.name: fn for fn in complexity._analyze_python_file(file)}

        self.assertEqual(fns["outer"].line_count, 2)
        self.assertEqual(fns["middle"].line_count, 2)
        self.assertEqual(fns["wrapper"].line_count, 2)
        self.assertEqual(fns["inner"].line_count, 14)

    def test_benchmark_still_passes(self):
        result = run_benchmark()
        self.assertEqual(result["precision"], 1.0)
        self.assertEqual(result["recall"], 1.0)
        self.assertEqual(result["f1"], 1.0)


if __name__ == "__main__":
    unittest.main()
