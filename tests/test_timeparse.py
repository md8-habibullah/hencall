import unittest
from datetime import date

from hencall.timeparse import (parse_clock, parse_dates, parse_days, parse_duration,
                                parse_month_day, parse_when)


class DurationTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_duration("25m"), 1500)
        self.assertEqual(parse_duration("1h30m"), 5400)
        self.assertEqual(parse_duration("90s"), 90)
        self.assertEqual(parse_duration("2h"), 7200)
        self.assertEqual(parse_duration("1h 5m 10s"), 3910)

    def test_not_a_duration(self):
        for text in ("", "0m", "6am", "06:30", "abc", "m", "5"):
            self.assertIsNone(parse_duration(text), text)


class ClockTests(unittest.TestCase):
    def test_valid(self):
        cases = {"6:30": "06:30", "06:30": "06:30", "6:30pm": "18:30", "6:30 PM": "18:30",
                 "12am": "00:00", "12pm": "12:00", "6am": "06:00", "0630": "06:30", "1830": "18:30",
                 "18:30:15": "18:30:15", "11:59pm": "23:59", "6p": "18:00", "12:30am": "00:30"}
        for text, want in cases.items():
            self.assertEqual(parse_clock(text), want, text)

    def test_invalid(self):
        for text in ("25:00", "6", "13pm", "0am", "12:60", "6:30:99", "noon", ""):
            with self.assertRaises(ValueError, msg=text):
                parse_clock(text)

    def test_when_picks_duration_before_clock(self):
        self.assertEqual(parse_when("5m"), ("duration", 300))
        self.assertEqual(parse_when("5am"), ("clock", "05:00"))
        self.assertEqual(parse_when("17:45"), ("clock", "17:45"))


class DaysTests(unittest.TestCase):
    def test_lists_ranges_presets(self):
        self.assertEqual(parse_days("mon,wed,fri"), [0, 2, 4])
        self.assertEqual(parse_days("mon-fri"), [0, 1, 2, 3, 4])
        self.assertEqual(parse_days("fri-mon"), [0, 4, 5, 6])
        self.assertEqual(parse_days("weekends"), [5, 6])
        self.assertEqual(parse_days("Monday, Sunday"), [0, 6])
        self.assertEqual(parse_days("daily"), list(range(7)))

    def test_invalid(self):
        for text in ("", "xyz", "mo", "mon-xyz"):
            with self.assertRaises(ValueError, msg=text):
                parse_days(text)


class MonthAndDateTests(unittest.TestCase):
    def test_month_day(self):
        self.assertEqual(parse_month_day("15"), 15)
        self.assertEqual(parse_month_day("last"), -1)
        for bad in ("0", "32", "x", ""):
            with self.assertRaises(ValueError, msg=bad):
                parse_month_day(bad)

    def test_dates(self):
        today = date(2026, 12, 7)
        self.assertEqual(parse_dates("today", today), ["2026-12-07"])
        self.assertEqual(parse_dates("tomorrow,2027-01-01", today), ["2026-12-08", "2027-01-01"])
        self.assertEqual(parse_dates("2026-12-25,2026-12-25", today), ["2026-12-25"])
        with self.assertRaises(ValueError):
            parse_dates("25/12/2026", today)


if __name__ == "__main__":
    unittest.main()


class ParseSpanTests(unittest.TestCase):
    def test_every_way_to_write_a_length(self):
        from hencall.timeparse import parse_span
        cases = {"25m": 1500, "1h30m": 5400, "90s": 90, "1h": 3600, "5:00": 300, "0:30": 30, "1:30:00": 5400,
                 "10": 600, " 2 h ": 7200, "2H15M": 8100, "99:59:59": 359999}
        for text, seconds in cases.items():
            self.assertEqual(parse_span(text), seconds, text)

    def test_what_is_not_a_length(self):
        from hencall.timeparse import parse_span
        for text in ("", "0", "0s", "0:00", "abc", "1:75", "1:2:3:4", "-5m", "5x", "1.5h"):
            with self.assertRaises(ValueError, msg=text):
                parse_span(text)

    def test_the_longest_length(self):
        from hencall.timeparse import parse_span
        with self.assertRaisesRegex(ValueError, "99 hours"):
            parse_span("100:00:00")
