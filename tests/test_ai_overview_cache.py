import unittest
from unittest.mock import patch

from fastapi import HTTPException

from api import main as api_main


class _BrokenCache(dict):
    def get(self, _key, _default=None):
        raise RuntimeError("cache read failure")

    def __setitem__(self, _key, _value):
        raise RuntimeError("cache write failure")


class TestAIOverviewCache(unittest.TestCase):
    def setUp(self):
        api_main.SCANS.clear()
        api_main.OVERVIEW_CACHE.clear()
        api_main.LATEST_SCAN_ID = None

    def test_caches_overview_per_scan_and_regenerates_for_new_scan(self):
        scan1 = api_main.create_scan(api_main.ScanRequest(path="analyzer/fixtures"))
        scan2 = api_main.create_scan(api_main.ScanRequest(path="analyzer/fixtures"))

        calls = []

        def fake_generate(scan_result):
            calls.append(scan_result["scan_id"])
            return {"available": True, "message": None, "overview": f"Overview for {scan_result['scan_id']}"}

        with patch.object(api_main, "generate_overview", side_effect=fake_generate):
            first = api_main.ai_overview(api_main.AIRequest(scan_id=scan1["scan_id"]))
            second = api_main.ai_overview(api_main.AIRequest(scan_id=scan1["scan_id"]))
            third = api_main.ai_overview(api_main.AIRequest(scan_id=scan2["scan_id"]))

        self.assertEqual(calls, [scan1["scan_id"], scan2["scan_id"]])
        self.assertEqual(first, second)
        self.assertEqual(first["overview"], f"Overview for {scan1['scan_id']}")
        self.assertEqual(third["overview"], f"Overview for {scan2['scan_id']}")

    def test_unavailable_overview_is_not_cached(self):
        scan = api_main.create_scan(api_main.ScanRequest(path="analyzer/fixtures"))
        responses = [
            {"available": False, "message": "temporary timeout", "overview": None},
            {"available": True, "message": None, "overview": "Recovered overview"},
        ]

        with patch.object(api_main, "generate_overview", side_effect=responses) as mock_gen:
            err_res = api_main.ai_overview(api_main.AIRequest(scan_id=scan["scan_id"]))
            ok_res = api_main.ai_overview(api_main.AIRequest(scan_id=scan["scan_id"]))
            cached_res = api_main.ai_overview(api_main.AIRequest(scan_id=scan["scan_id"]))

        self.assertFalse(err_res["available"])
        self.assertTrue(ok_res["available"])
        self.assertEqual(cached_res["overview"], "Recovered overview")
        self.assertEqual(mock_gen.call_count, 2)

    def test_cache_failures_are_handled_gracefully(self):
        scan = api_main.create_scan(api_main.ScanRequest(path="analyzer/fixtures"))
        with (
            patch.object(api_main, "OVERVIEW_CACHE", _BrokenCache()),
            patch.object(
                api_main,
                "generate_overview",
                return_value={"available": True, "message": None, "overview": "Fresh overview"},
            ) as mock_gen,
        ):
            res = api_main.ai_overview(api_main.AIRequest(scan_id=scan["scan_id"]))

        self.assertTrue(res["available"])
        self.assertEqual(res["overview"], "Fresh overview")
        self.assertEqual(mock_gen.call_count, 1)

    def test_missing_scan_returns_404_even_if_cache_populated(self):
        api_main.OVERVIEW_CACHE["stale-id"] = {"available": True, "message": None, "overview": "Stale"}
        with self.assertRaises(HTTPException) as ctx:
            api_main.ai_overview(api_main.AIRequest(scan_id="stale-id"))
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
