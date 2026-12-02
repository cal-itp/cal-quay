"""Tests for pull_stops.py filtering and route_type handling."""

import unittest
import pandas as pd

from scripts.pull_stops import _rail_only, _union_route_types


class RailFilterTests(unittest.TestCase):
    """Tests for rail-only stop filtering."""

    def test_rail_only_single_type(self):
        """A stop with only rail types should be excluded."""
        self.assertTrue(_rail_only("0"))  # tram/light rail
        self.assertTrue(_rail_only("1"))  # subway
        self.assertTrue(_rail_only("2"))  # rail

    def test_rail_only_multiple_rail_types(self):
        """A stop with multiple rail types should be excluded."""
        self.assertTrue(_rail_only("0,1"))
        self.assertTrue(_rail_only("1,2"))
        self.assertTrue(_rail_only("0,1,2"))

    def test_mixed_rail_and_bus(self):
        """A stop with bus (3+) and rail should be kept."""
        self.assertFalse(_rail_only("0,3"))  # light rail + bus
        self.assertFalse(_rail_only("1,3"))  # subway + bus
        self.assertFalse(_rail_only("3"))    # bus only
        self.assertFalse(_rail_only("3,4"))  # bus + trolleybus

    def test_empty_route_types(self):
        """A stop with no route_types should be kept (not filtered as rail)."""
        self.assertFalse(_rail_only(""))
        self.assertFalse(_rail_only(None))

    def test_union_route_types(self):
        """Union of multiple route_type arrays into sorted string."""
        series = pd.Series([["0", "1"], ["2"], []])
        result = _union_route_types(series)
        # Should collect 0, 1, 2 from the arrays
        self.assertEqual(result, "0,1,2")

    def test_union_route_types_with_nans(self):
        """Union handles None/NaN values gracefully."""
        series = pd.Series([["0"], None, ["1"]])
        result = _union_route_types(series)
        self.assertEqual(result, "0,1")

    def test_union_route_types_empty(self):
        """Union of empty arrays returns empty string."""
        series = pd.Series([[], None])
        result = _union_route_types(series)
        self.assertEqual(result, "")


if __name__ == "__main__":
    unittest.main()
