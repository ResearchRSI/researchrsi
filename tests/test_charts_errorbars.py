"""A single run gets no error bar from charts.grouped_bars; cells with several seeds do. Needs matplotlib."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import matplotlib
    matplotlib.use("Agg")
    from gs import style
    from gs.style import charts
except ImportError:  # the gs core needs only the standard library; the style kit needs matplotlib
    charts = None


@unittest.skipIf(charts is None, "matplotlib not installed")
class ErrorBars(unittest.TestCase):
    def test_single_run_has_no_error_bar(self):
        plt = style.use()
        fig, ax = plt.subplots()
        charts.grouped_bars(ax, ["Test", "Validation"], ["A", "B"],
                            {"A": [0.5, [0.4, 0.5, 0.6]], "B": [0.6, [0.5, 0.7, 0.6]]},
                            {"A": "#4E2A84", "B": "#888888"}, ours="A")
        bars = [c for c in ax.containers if type(c).__name__ == "ErrorbarContainer"]
        self.assertEqual(len(bars), 2)   # one per method
        for c in bars:
            segs = c.lines[2][0].get_segments()
            self.assertEqual(len(segs), 1)   # only the Validation cell, which has three seeds
        plt.close(fig)


if __name__ == "__main__":
    unittest.main()
