import unittest
from unittest.mock import patch
from core import sales_analytics_service as svc


class FakeRow(dict):
    pass


class FakeResult:
    def __init__(self, row=None, rows=None):
        self.row = row or FakeRow()
        self.rows = rows or []
    def fetchone(self): return self.row
    def fetchall(self): return self.rows


class FakeConn:
    calls = []
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self, sql, params=()):
        FakeConn.calls.append((sql, params))
        if "AS v" in sql:
            return FakeResult(FakeRow(v=1000))
        if "AS uom" in sql:
            return FakeResult(rows=[FakeRow(uom="Nos",quantity=4)])
        return FakeResult(rows=[])


class V0310AnalyticsTests(unittest.TestCase):
    @patch.object(svc, "get_connection", return_value=FakeConn())
    def test_quantity_query_groups_by_uom(self, _):
        FakeConn.calls.clear()
        rows = svc.get_sales_quantity_by_uom({})
        self.assertEqual(rows[0]["uom"], "Nos")
        self.assertTrue(any("GROUP BY COALESCE(NULLIF(TRIM(f.uom)" in sql for sql,_ in FakeConn.calls))

    @patch.object(svc, "get_connection", return_value=FakeConn())
    def test_mom_and_yoy_periods(self, _):
        FakeConn.calls.clear()
        result = svc.get_sales_period_comparison({}, "2026-01", "MoM")
        self.assertEqual(result["previous_period"], "2025-12")
        result = svc.get_sales_period_comparison({}, "2026-04", "YoY")
        self.assertEqual(result["previous_period"], "2025-04")


if __name__ == "__main__":
    unittest.main()
