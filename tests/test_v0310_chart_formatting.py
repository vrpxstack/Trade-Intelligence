import unittest
import pandas as pd
from ui.formatting import format_indian_number, indian_plotly_chart


class V0310ChartFormattingTests(unittest.TestCase):
    def test_axis_tick_labels_use_indian_grouping(self):
        df = pd.DataFrame({"Month":["2026-04","2026-05"],"Value":[12000000,35000000]})
        fig = indian_plotly_chart(df,"Month","Value","bar")
        ticks = list(fig.layout.yaxis.ticktext)
        self.assertIn("1,40,00,000", ticks)
        self.assertIn("3,50,00,000", ticks)
        self.assertNotIn("14,000,000", ticks)

    def test_chart_hover_values_use_indian_grouping(self):
        df = pd.DataFrame({"Month":["2026-04"],"Value":[12345678]})
        fig = indian_plotly_chart(df,"Month","Value","line")
        self.assertEqual(list(fig.data[0].customdata), ["1,23,45,678.00"])


if __name__ == "__main__":
    unittest.main()
