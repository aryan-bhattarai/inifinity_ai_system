"""Tests for finding Nepali (BS) dates in a question (``app.agent.date_hint``)."""

import unittest

from app.agent.date_hint import find_bs_dates, format_date_hint


class FindBsDatesTests(unittest.TestCase):
    def test_month_names_in_any_order_and_spelling(self) -> None:
        cases = {
            "What were total deposits on 2082 Ashadh 31?": ("2082-03-31",),
            "deposits on Ashadh 31, 2082": ("2082-03-31",),
            "loans on 31 Asar 2082": ("2082-03-31",),
            "balance on 2081 shrawan 1st": ("2081-04-01",),
            "from 2081 Poush 5 to 2082 Chaitra 30": ("2081-09-05", "2082-12-30"),
        }
        for question, expected in cases.items():
            with self.subTest(question):
                self.assertEqual(expected, find_bs_dates(question))

    def test_numeric_dates_are_bs_only_for_bs_years(self) -> None:
        self.assertEqual(("2082-03-31",), find_bs_dates("deposits on 2082-03-31"))
        self.assertEqual(("2082-03-05",), find_bs_dates("deposits on 2082/3/5"))
        self.assertEqual((), find_bs_dates("deposits on 2025-07-15"))  # an AD date

    def test_impossible_dates_and_plain_numbers_are_ignored(self) -> None:
        for question in ("2082 Ashadh 40", "2082-13-01", "branch 2082", "Magh festival"):
            with self.subTest(question):
                self.assertEqual((), find_bs_dates(question))

    def test_the_same_date_is_listed_once(self) -> None:
        self.assertEqual(("2082-03-31",), find_bs_dates("2082 Ashadh 31 vs 2082-03-31"))


class FormatDateHintTests(unittest.TestCase):
    def test_a_question_without_a_bs_date_adds_nothing(self) -> None:
        self.assertEqual("", format_date_hint("What are our total deposits?"))

    def test_the_hint_names_the_dates_and_the_conversion_tool(self) -> None:
        hint = format_date_hint("deposits on 2082 Ashadh 31")

        self.assertIn("2082-03-31", hint)
        self.assertIn("get_date_info", hint)


if __name__ == "__main__":
    unittest.main()
