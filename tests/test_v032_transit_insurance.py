import unittest
from unittest.mock import patch
from core import transit_insurance_service as svc

class FakeRow(dict): pass
class FakeConn:
    last_sql = []
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def execute(self,sql,params=()):
        self.sql=sql; self.params=params
        FakeConn.last_sql.append(sql)
        if "GROUP BY substr" in sql:
            if "f.sale_type='Domestic'" in sql: rows=[FakeRow(month="2026-04",amount_ex_gst=100,total_amount_inc_gst=105,invoice_count=1,line_count=1)]
            elif "f.sale_type='Export'" in sql: rows=[FakeRow(month="2026-04",amount_ex_gst=200,total_amount_inc_gst=210,invoice_count=1,line_count=1)]
            else: rows=[FakeRow(month="2026-04",amount_ex_gst=50,total_amount_inc_gst=52.5,invoice_count=1,line_count=1)]
            return FakeResult(rows)
        return FakeResult([])
class FakeResult:
    def __init__(self,rows): self.rows=rows
    def fetchall(self): return self.rows

class TransitTests(unittest.TestCase):
    @patch.object(svc,"get_connection",return_value=FakeConn())
    def test_returns_three_categories(self,_):
        result=svc.get_transit_monthly_sales("2026-04-01","2027-03-31",["Division A"],[])
        self.assertEqual(set(result),{"domestic","export","inter_branch"})
        self.assertEqual(result["domestic"][0]["amount_ex_gst"],100)
    @patch.object(svc,"get_connection",return_value=FakeConn())
    def test_marketing_and_bank_charges_are_excluded_from_all_tables(self,_):
        FakeConn.last_sql.clear()
        svc.get_transit_monthly_sales()
        self.assertEqual(len(FakeConn.last_sql), 3)
        for sql in FakeConn.last_sql:
            self.assertIn("sale_category", sql)
            self.assertIn("Bank Charges", sql)
            self.assertIn("Marketing", sql)

    @patch.object(svc,"get_connection",return_value=FakeConn())
    def test_sample_sales_not_excluded(self,_):
        svc.get_transit_monthly_sales()
        # Query deliberately has no Sale Nature predicate, so Sample rows remain included.
        self.assertTrue(FakeConn.last_sql)
        self.assertTrue(all("sale_nature" not in sql.lower() for sql in FakeConn.last_sql))
        self.assertTrue(any("sale_classification" in sql and "Inter-Branch Sale" in sql for sql in FakeConn.last_sql))

if __name__=="__main__": unittest.main()
