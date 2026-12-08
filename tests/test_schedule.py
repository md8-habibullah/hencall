import unittest
from datetime import date, datetime

from hencall.model import Alarm, describe
from hencall.schedule import cursor, next_fire, resolve_once_date


def ts(y, mo, d, h=0, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s).timestamp()


def alarm(**kw):
    base = dict(id=1, time="06:30")
    base.update(kw)
    return Alarm.from_dict(base)


class NextFireTests(unittest.TestCase):
    # 2026-12-07 is a Monday.
    def test_daily_today_then_tomorrow(self):
        a = alarm(repeat="daily")
        self.assertEqual(next_fire(a, ts(2026, 12, 7, 6, 29)), ts(2026, 12, 7, 6, 30))
        self.assertEqual(next_fire(a, ts(2026, 12, 7, 6, 31)), ts(2026, 12, 8, 6, 30))

    def test_strictly_after(self):
        a = alarm(repeat="daily")
        self.assertEqual(next_fire(a, ts(2026, 12, 7, 6, 30)), ts(2026, 12, 8, 6, 30))

    def test_weekly(self):
        a = alarm(repeat="weekly", days=[0, 2])  # Mon, Wed
        self.assertEqual(next_fire(a, ts(2026, 12, 7, 7)), ts(2026, 12, 9, 6, 30))
        self.assertEqual(next_fire(a, ts(2026, 12, 9, 7)), ts(2026, 12, 14, 6, 30))

    def test_monthly_clamps_to_short_months(self):
        a = alarm(repeat="monthly", month_day=31)
        self.assertEqual(next_fire(a, ts(2026, 1, 31, 7)), ts(2026, 2, 28, 6, 30))
        self.assertEqual(next_fire(a, ts(2026, 3, 31, 7)), ts(2026, 4, 30, 6, 30))
        self.assertEqual(next_fire(alarm(repeat="monthly", month_day=15), ts(2026, 12, 15, 7)),
                         ts(2027, 1, 15, 6, 30))

    def test_monthly_last_day_and_leap_year(self):
        a = alarm(repeat="monthly", month_day=-1)
        self.assertEqual(next_fire(a, ts(2028, 2, 1)), ts(2028, 2, 29, 6, 30))
        self.assertEqual(next_fire(a, ts(2026, 2, 1)), ts(2026, 2, 28, 6, 30))

    def test_once_and_dates(self):
        once = alarm(repeat="once", dates=["2026-12-25"])
        self.assertEqual(next_fire(once, ts(2026, 12, 1)), ts(2026, 12, 25, 6, 30))
        self.assertIsNone(next_fire(once, ts(2026, 12, 26)))
        many = alarm(repeat="dates", dates=["2026-12-25", "2026-12-10", "2027-01-01"])
        self.assertEqual(next_fire(many, ts(2026, 12, 1)), ts(2026, 12, 10, 6, 30))
        self.assertEqual(next_fire(many, ts(2026, 12, 11)), ts(2026, 12, 25, 6, 30))
        self.assertIsNone(next_fire(many, ts(2027, 1, 2)))

    def test_seconds_in_time(self):
        a = alarm(time="06:30:15", repeat="daily")
        self.assertEqual(next_fire(a, ts(2026, 12, 7, 6, 30)), ts(2026, 12, 7, 6, 30, 15))

    def test_disabled_never_fires(self):
        self.assertIsNone(next_fire(alarm(repeat="daily", enabled=False), 0))

    def test_cursor_is_latest_of_armed_and_fired(self):
        a = alarm(repeat="daily", armed_from=100.0, last_fired=50.0)
        self.assertEqual(cursor(a), 100.0)
        a.last_fired = 200.0
        self.assertEqual(cursor(a), 200.0)

    def test_resolve_once_date(self):
        now = datetime(2026, 12, 7, 6, 0)
        self.assertEqual(resolve_once_date("06:30", now), "2026-12-07")
        self.assertEqual(resolve_once_date("05:30", now), "2026-12-08")


class ValidateAndDescribeTests(unittest.TestCase):
    def test_invalid_records(self):
        for bad in (dict(repeat="weekly", days=[]), dict(repeat="weekly", days=[7]),
                    dict(repeat="monthly", month_day=0), dict(repeat="once", dates=[]),
                    dict(repeat="once", dates=["2026-12-01", "2026-12-02"]),
                    dict(repeat="sometimes"), dict(time="25:00"), dict(snooze_minutes=500)):
            with self.assertRaises(ValueError, msg=str(bad)):
                alarm(**bad)

    def test_describe(self):
        self.assertEqual(describe(alarm(repeat="daily")), "Every day")
        self.assertEqual(describe(alarm(repeat="weekly", days=[0, 1, 2, 3, 4])), "Weekdays")
        self.assertEqual(describe(alarm(repeat="weekly", days=[5, 6])), "Weekends")
        self.assertEqual(describe(alarm(repeat="weekly", days=list(range(7)))), "Every day")
        self.assertEqual(describe(alarm(repeat="weekly", days=[0, 2, 4])), "Mon, Wed, Fri")
        self.assertEqual(describe(alarm(repeat="monthly", month_day=1)), "Monthly on the 1st")
        self.assertEqual(describe(alarm(repeat="monthly", month_day=22)), "Monthly on the 22nd")
        self.assertEqual(describe(alarm(repeat="monthly", month_day=13)), "Monthly on the 13th")
        self.assertEqual(describe(alarm(repeat="monthly", month_day=-1)), "Monthly, last day")
        self.assertEqual(describe(alarm(repeat="once", dates=["2026-12-25"]), today=date(2026, 12, 7)), "Once on 25 Dec")
        self.assertEqual(describe(alarm(repeat="once", dates=["2027-01-02"]), today=date(2026, 12, 7)), "Once on 2 Jan 2027")
        self.assertEqual(describe(alarm(repeat="dates", dates=["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]),
                                  today=date(2026, 6, 1)),
                         "1 Dec, 2 Dec, 3 Dec and 1 more")
        self.assertEqual(describe(alarm(repeat="once", dates=["2026-12-25"], timer=True)), "Timer")


class IntervalTests(unittest.TestCase):
    """'Every 30 minutes' records are reminders (see reminders.py); 2026-12-07 is a Monday."""

    def every(self, **kw):
        base = dict(repeat="every", every_minutes=30)
        base.update(kw)
        return alarm(**base)

    def test_a_reminder_has_no_clock_time(self):
        self.assertIsNone(next_fire(self.every(time="09:00"), ts(2026, 12, 7, 6)))
        self.assertIsNone(next_fire(self.every(time="09:00", until="18:00"), ts(2026, 12, 7, 6)))

    def test_validation(self):
        for bad in (dict(every_minutes=0), dict(every_minutes=1441), dict(every_minutes=True),
                    dict(until="08:00", time="09:00"), dict(days=[7])):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.every(**{"time": "09:00", **bad})
        self.assertEqual(self.every(time="09:00", until="6pm").until, "18:00")  # normalised like any clock time

    def test_describe(self):
        self.assertEqual(describe(self.every()), "Every 30 min")
        self.assertEqual(describe(self.every(every_minutes=60)), "Every hour")
        self.assertEqual(describe(self.every(every_minutes=120)), "Every 2 h")
        self.assertEqual(describe(self.every(every_minutes=90)), "Every 90 min")
        self.assertEqual(describe(self.every(every_minutes=60, time="09:00", until="18:00", days=[0, 1, 2, 3, 4])),
                         "Every hour, 09:00-18:00, weekdays")
        self.assertEqual(describe(self.every(days=[5, 6])), "Every 30 min, weekends")
        self.assertEqual(describe(self.every(days=list(range(7)))), "Every 30 min")


if __name__ == "__main__":
    unittest.main()
