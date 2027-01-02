import unittest

from scripts.discover_national_areas import latest_year_window, exact_season_option, select_exact_window, require_selected_option
from scripts.download_statistics import CSV_FIELDS, classify_data_status


class CurrentSeasonTests(unittest.TestCase):
    def test_catalogue_uses_latest_available_hunting_season(self):
        starts = [
            {"label": "1990/1991", "value": "1990"},
            {"label": "2025/2026", "value": "2025"},
            {"label": "2026/2027", "value": "2026"},
        ]
        ends = [
            {"label": "2026/2027", "value": "2026"},
        ]
        start, end = latest_year_window(starts, ends)
        self.assertEqual(start["label"], "2026/2027")
        self.assertEqual(end["label"], "2026/2027")

    def test_report4_third_column_is_end_reported_flag_not_hunting_season(self):
        self.assertEqual(CSV_FIELDS[2], "slutrapporterat")
        self.assertNotIn("jaktsasong", CSV_FIELDS)

    def test_empty_current_season_is_not_parser_failure(self):
        self.assertEqual(classify_data_status(0, {"tables": [{"rows": []}]}), "no_rendered_rows")

    def test_unrecognized_table_is_distinguished(self):
        self.assertEqual(classify_data_status(0, {"tables": [{"rows": [["Other", "Header"]]}]}),
                         "unrecognized_table_structure")

    def test_data_rows_are_detected(self):
        self.assertEqual(classify_data_status(3, {"tables": [{"rows": []}]}), "data_rows")


class ExactSeasonTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def choice(label, value, disabled=False):
        return dict(label=label, value=value, disabled=disabled)

    def test_exact_label_not_latest_or_inferred_value(self):
        wanted = self.choice("2026/2027", "internal-26")
        future = self.choice("2027/2028", "internal-27")
        self.assertEqual(exact_season_option([wanted, future], "2026/2027"), wanted)

    def test_missing_disabled_ambiguous_or_duplicate_value_rejected(self):
        wanted = self.choice("2026/2027", "internal-26")
        for options in (
            [self.choice("2027/2028", "internal-27")],
            [dict(wanted, disabled=True)], [dict(wanted, value="")],
            [wanted, dict(wanted, value="other")],
            [wanted, self.choice("2027/2028", wanted["value"])],
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                exact_season_option(options, "2026/2027")

    async def test_select_exact_window_reads_both_after_end_selection(self):
        from unittest.mock import AsyncMock, Mock
        wanted = self.choice("2026/2027", "start-26")
        end = self.choice("2026/2027", "end-26")
        future = self.choice("2027/2028", "future")
        def select(w):
            obj = Mock()
            obj.select_option = AsyncMock()
            obj.locator.side_effect = lambda name: Mock(
                evaluate_all=AsyncMock(return_value=[w, future] if name == "option" else [w]))
            return obj
        a, b = select(wanted), select(end)
        page = Mock(wait_for_timeout=AsyncMock())
        self.assertEqual(await select_exact_window(page, a, b, "2026/2027"), (wanted, end))
        a.select_option.assert_awaited_once_with(value="start-26")
        b.select_option.assert_awaited_once_with(value="end-26")

    async def test_changed_readback_rejected(self):
        from unittest.mock import AsyncMock, Mock
        wanted = self.choice("2026/2027", "start-26")
        for observed in ([], [self.choice("2027/2028", "future")], [dict(wanted, disabled=True)], [wanted, wanted]):
            select = Mock()
            select.locator.return_value.evaluate_all = AsyncMock(return_value=observed)
            with self.subTest(observed=observed), self.assertRaisesRegex(ValueError, "readback"):
                await require_selected_option(select, wanted)


if __name__ == "__main__":
    unittest.main()
