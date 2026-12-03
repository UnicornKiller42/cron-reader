"""Tests for the five-field cron reader."""

import json
import unittest
from datetime import datetime

from cron_reader import CronError, describe, next_runs, read_schedule, read_week, week_heat


CANONICAL = "Every 15 minutes, from 09:00 to 17:59, Monday to Friday"


class DescribeTests(unittest.TestCase):
    def test_default_example(self):
        self.assertEqual(describe("*/15 9-17 * * 1-5"), CANONICAL)

    def test_ignores_extra_space_and_weekday_name_case(self):
        self.assertEqual(describe("  */15   9-17\t* *  1-5  "), CANONICAL)
        self.assertEqual(describe("*/15 9-17 * * MON-FRI"), CANONICAL)
        self.assertEqual(describe("*/15 9-17 * * mon-fri"), CANONICAL)

    def test_common_schedules(self):
        cases = {
            "* * * * *": "Every minute",
            "*/1 * * * *": "Every minute",
            "*/15 * * * *": "Every 15 minutes",
            "0 * * * *": "Every hour, on the hour",
            "30 * * * *": "Every hour, at minute 30",
            "0 0 * * *": "Every day at 00:00",
            "0 9 * * *": "Every day at 09:00",
            "30 14 * * *": "Every day at 14:30",
            "0 9 * * 1-5": "At 09:00, Monday to Friday",
            "0 0 1 * *": "At 00:00 on the 1st of every month",
            "0 12 * * 0": "At 12:00 on Sunday",
            "0 12 * * 7": "At 12:00 on Sunday",
            "0 12 * * SUN": "At 12:00 on Sunday",
            "0 0 * * MON": "At 00:00 on Monday",
            "0 0 * JAN *": "At 00:00 every day in January",
            "0 0 * jan *": "At 00:00 every day in January",
            "0 0 * JAN-MAR *": "At 00:00 every day from January to March",
            "0 0 * JAN,JUN,DEC *": "At 00:00 every day in January, June, and December",
            "15,45 0 * * *": "Every day at 00:15 and 00:45",
            "0 9,17 * * *": "Every day at 09:00 and 17:00",
            "0 0 1 * MON": "At 00:00 on the 1st of the month, or on Monday",
            "0 0 1 * 1": "At 00:00 on the 1st of the month, or on Monday",
            "0 0 1,15 * *": "At 00:00 on the 1st and 15th of every month",
            "0 9 * * 1,3,5": "At 09:00 on Monday, Wednesday, and Friday",
            "0 9 * * MON,WED,FRI": "At 09:00 on Monday, Wednesday, and Friday",
            "*/10 0-2 * * *": "Every 10 minutes, from 00:00 to 02:59",
            "0 */2 * * *": "Every 2 hours, on the hour",
            "30 */2 * * *": "Every 2 hours, at minute 30",
            "* 9-17 * * 1-5": "Every minute from 09:00 to 17:59, Monday to Friday",
            "0 9 1 1 *": "At 09:00 on the 1st of January",
            "0 9 1 JAN *": "At 09:00 on the 1st of January",
            "0 0 1 JAN MON": "At 00:00 on the 1st of January, or on Monday in January",
            "0 9-17 * * 1-5": "Every hour from 09:00 to 17:00, Monday to Friday",
            "1-10/2 * * * *": "Every 2 minutes from 01 through 10",
            "0 0 31 2 *": "At 00:00 on the 31st of February",
            "*/15 9-17 * JAN MON-FRI": (
                "Every 15 minutes, from 09:00 to 17:59, Monday to Friday in January"
            ),
        }
        for expression, expected in cases.items():
            with self.subTest(expression=expression):
                self.assertEqual(describe(expression), expected)

    def test_step_that_does_not_divide_the_field_lists_values(self):
        self.assertEqual(
            describe("*/40 * * * *"),
            "Every day at minutes 00 and 40 past every hour",
        )
        self.assertEqual(
            describe("0 */5 * * *"),
            "Every day at minute 00 of hours 00, 05, 10, 15, and 20",
        )


class ErrorTests(unittest.TestCase):
    def assert_error(self, expression, message):
        with self.assertRaises(CronError) as caught:
            describe(expression)
        self.assertEqual(str(caught.exception), message)
        with self.assertRaises(CronError) as caught_again:
            next_runs(expression, datetime(2026, 11, 30), 1)
        self.assertEqual(str(caught_again.exception), message)

    def test_empty(self):
        self.assert_error("   ", "Enter a schedule, for example */15 9-17 * * 1-5.")

    def test_field_count(self):
        self.assert_error(
            "* * * *",
            "Use five fields: minute, hour, day of the month, month, and day of the week. This has 4.",
        )
        self.assert_error(
            "0 0 0 0 0 0",
            "Use five fields: minute, hour, day of the month, month, and day of the week. This has 6.",
        )

    def test_each_field_names_itself_when_the_value_is_out_of_range(self):
        self.assert_error("60 * * * *", 'The minute field "60" is outside 0 to 59.')
        self.assert_error("0 24 * * *", 'The hour field "24" is outside 0 to 23.')
        self.assert_error("0 0 0 * *", 'The day-of-month field "0" is outside 1 to 31.')
        self.assert_error("0 0 32 * *", 'The day-of-month field "32" is outside 1 to 31.')
        self.assert_error("0 0 1 13 *", 'The month field "13" is outside 1 to 12.')
        self.assert_error("0 0 * * 8", 'The day-of-week field "8" is outside 0 to 7.')

    def test_bad_names_and_tokens(self):
        self.assert_error(
            "0 0 1 FOO *",
            'The month field "FOO" is not a month. Use 1 to 12 or a name like JAN.',
        )
        self.assert_error(
            "0 0 1 JAN,FOO *",
            'The month field "FOO" is not a month. Use 1 to 12 or a name like JAN.',
        )
        self.assert_error(
            "0 0 * * FUN",
            'The day-of-week field "FUN" is not a weekday. Use 0 to 7 or a name like MON.',
        )
        self.assert_error(
            "a * * * *",
            'The minute field "a" is not a number, *, a range, a list, or a step.',
        )
        self.assert_error(
            "0 0 ? * *",
            'The day-of-month field "?" is not a number, *, a range, a list, or a step.',
        )

    def test_step_and_range_problems(self):
        self.assert_error(
            "*/0 * * * *",
            'The minute field "*/0" has a step of 0. Use a step of 1 or more.',
        )
        self.assert_error(
            "0 10-5 * * *",
            'The hour field "10-5" is backwards. Put the smaller number first.',
        )
        self.assert_error(
            "0 0 * * FRI-MON",
            'The day-of-week field "FRI-MON" is backwards. Put the earlier day first.',
        )
        self.assert_error(
            "0 0 * DEC-JAN *",
            'The month field "DEC-JAN" is backwards. Put the earlier month first.',
        )
        self.assert_error(
            "1, * * * *",
            'The minute field "1," has an empty item in the list.',
        )


class NextRunTests(unittest.TestCase):
    def test_workday_window_before_it_opens(self):
        start = datetime(2026, 11, 30, 8, 0, 0)  # Monday
        self.assertEqual(
            next_runs("*/15 9-17 * * 1-5", start, 5),
            [
                datetime(2026, 11, 30, 9, 0),
                datetime(2026, 11, 30, 9, 15),
                datetime(2026, 11, 30, 9, 30),
                datetime(2026, 11, 30, 9, 45),
                datetime(2026, 11, 30, 10, 0),
            ],
        )

    def test_exact_minute_is_included_and_a_later_second_is_not(self):
        on_the_minute = datetime(2026, 11, 30, 9, 0, 0)
        just_after = datetime(2026, 11, 30, 9, 0, 1)
        self.assertEqual(next_runs("0 9 * * *", on_the_minute, 1), [on_the_minute])
        self.assertEqual(
            next_runs("0 9 * * *", just_after, 1),
            [datetime(2026, 12, 1, 9, 0)],
        )

    def test_either_day_of_month_or_weekday_matches(self):
        # Dec 1, 2026 is a Tuesday, so it matches the day-of-month but not Monday.
        start = datetime(2026, 11, 30, 12, 0)
        self.assertEqual(
            next_runs("0 0 1 * 1", start, 5),
            [
                datetime(2026, 12, 1, 0, 0),
                datetime(2026, 12, 7, 0, 0),
                datetime(2026, 12, 14, 0, 0),
                datetime(2026, 12, 21, 0, 0),
                datetime(2026, 12, 28, 0, 0),
            ],
        )

    def test_star_in_one_day_field_does_not_use_the_other(self):
        start = datetime(2026, 11, 30, 0, 0)
        self.assertEqual(next_runs("0 0 1 * *", start, 1), [datetime(2026, 12, 1, 0, 0)])
        self.assertEqual(
            next_runs("0 0 * * 1", datetime(2026, 11, 30, 0, 1), 1),
            [datetime(2026, 12, 7, 0, 0)],
        )

    def test_sunday_names_and_numbers(self):
        start = datetime(2026, 11, 30, 0, 0)
        expected = [datetime(2026, 12, 6, 0, 0)]
        self.assertEqual(next_runs("0 0 * * 0", start, 1), expected)
        self.assertEqual(next_runs("0 0 * * 7", start, 1), expected)
        self.assertEqual(next_runs("0 0 * * SUN", start, 1), expected)
        self.assertEqual(next_runs("0 0 * * sun", start, 1), expected)

    def test_weekday_schedule_rolls_over_the_weekend(self):
        friday_evening = datetime(2026, 11, 27, 18, 0)
        self.assertEqual(
            next_runs("0 9 * * 1-5", friday_evening, 1),
            [datetime(2026, 11, 30, 9, 0)],
        )
        last_friday_slot = datetime(2026, 11, 27, 17, 45, 0)
        self.assertEqual(
            next_runs("*/15 9-17 * * 1-5", last_friday_slot, 2),
            [
                datetime(2026, 11, 27, 17, 45),
                datetime(2026, 11, 30, 9, 0),
            ],
        )

    def test_day_31_skips_short_months(self):
        start = datetime(2026, 1, 31, 0, 0, 1)
        self.assertEqual(
            next_runs("0 0 31 * *", start, 3),
            [
                datetime(2026, 3, 31, 0, 0),
                datetime(2026, 5, 31, 0, 0),
                datetime(2026, 7, 31, 0, 0),
            ],
        )

    def test_leap_day_and_month_name(self):
        self.assertEqual(
            next_runs("0 0 29 2 *", datetime(2026, 3, 1), 1),
            [datetime(2028, 2, 29, 0, 0)],
        )
        self.assertEqual(
            next_runs("0 0 1 JAN *", datetime(2026, 11, 30), 1),
            [datetime(2027, 1, 1, 0, 0)],
        )

    def test_restricted_day_fields_still_honor_the_month(self):
        self.assertEqual(
            next_runs("0 0 1 JAN MON", datetime(2026, 11, 30), 5),
            [
                datetime(2027, 1, 1, 0, 0),
                datetime(2027, 1, 4, 0, 0),
                datetime(2027, 1, 11, 0, 0),
                datetime(2027, 1, 18, 0, 0),
                datetime(2027, 1, 25, 0, 0),
            ],
        )

    def test_names_match_numbers(self):
        start = datetime(2026, 11, 30, 8, 0)
        numbers = next_runs("*/15 9-17 * * 1-5", start, 3)
        self.assertEqual(next_runs("*/15 9-17 * * MON-FRI", start, 3), numbers)
        self.assertEqual(next_runs("0 0 * * MON,WED,FRI", start, 3), next_runs("0 0 * * 1,3,5", start, 3))

    def test_lists_ranges_and_steps(self):
        start = datetime(2026, 11, 30, 0, 0)
        self.assertEqual(
            next_runs("1-10/2,20 * * * *", start, 6),
            [
                datetime(2026, 11, 30, 0, 1),
                datetime(2026, 11, 30, 0, 3),
                datetime(2026, 11, 30, 0, 5),
                datetime(2026, 11, 30, 0, 7),
                datetime(2026, 11, 30, 0, 9),
                datetime(2026, 11, 30, 0, 20),
            ],
        )
        self.assertEqual(
            next_runs("0 */2 * * *", datetime(2026, 11, 30, 0, 0, 1), 3),
            [
                datetime(2026, 11, 30, 2, 0),
                datetime(2026, 11, 30, 4, 0),
                datetime(2026, 11, 30, 6, 0),
            ],
        )

    def test_schedule_that_never_runs(self):
        with self.assertRaises(CronError) as caught:
            next_runs("0 0 31 2 *", datetime(2026, 1, 1), 1)
        self.assertEqual(
            str(caught.exception),
            "This schedule does not run in the next 8 years. Check the day and month.",
        )


class ReadScheduleTests(unittest.TestCase):
    def test_success_payload(self):
        payload = json.loads(read_schedule("0 9 * * 1-5", 2026, 11, 30, 8, 0, 0, 2))
        self.assertEqual(
            payload,
            {
                "ok": True,
                "description": "At 09:00, Monday to Friday",
                "runs": [
                    "Monday, November 30, 2026 at 09:00",
                    "Tuesday, December 1, 2026 at 09:00",
                ],
            },
        )

    def test_error_payload_names_the_field(self):
        payload = json.loads(read_schedule("60 * * * *", 2026, 11, 30, 0, 0, 0))
        self.assertEqual(
            payload,
            {"ok": False, "error": 'The minute field "60" is outside 0 to 59.'},
        )

    def test_impossible_schedule_is_an_error(self):
        payload = json.loads(read_schedule("0 0 31 2 *", "2026", "1", "1", "0", "0", "0", "1"))
        self.assertFalse(payload["ok"])
        self.assertIn("does not run", payload["error"])


class WeekHeatTests(unittest.TestCase):
    # Monday, November 30, 2026 at 08:00
    START = datetime(2026, 11, 30, 8, 0, 0)

    def test_weekday_morning_has_one_run_on_each_weekday(self):
        heat = week_heat("0 9 * * 1-5", self.START)
        self.assertEqual(len(heat["days"]), 7)
        self.assertEqual(
            [day["label"] for day in heat["days"]],
            ["Mon Nov 30", "Tue Dec 1", "Wed Dec 2", "Thu Dec 3", "Fri Dec 4", "Sat Dec 5", "Sun Dec 6"],
        )
        for index, day in enumerate(heat["days"]):
            expected = 1 if index < 5 else 0
            self.assertEqual(day["counts"][9], expected)
            self.assertEqual(sum(day["counts"]), expected)
        self.assertEqual(heat["total"], 5)
        self.assertEqual(heat["summary"], "5 runs in the next 7 days.")

    def test_work_hours_example_counts_four_runs_per_hour(self):
        heat = week_heat("*/15 9-17 * * 1-5", self.START)
        monday = heat["days"][0]
        self.assertEqual(monday["counts"][8], 0)
        self.assertEqual(monday["counts"][9:18], [4] * 9)
        self.assertEqual(monday["levels"][9], 4)
        self.assertEqual(heat["total"], 5 * 36)
        self.assertEqual(heat["busiest"], 4)
        self.assertEqual(sum(heat["days"][5]["counts"]), 0)

    def test_hours_before_now_do_not_count(self):
        start = datetime(2026, 11, 30, 10, 30, 0)
        heat = week_heat("0 * * * *", start)
        today = heat["days"][0]["counts"]
        self.assertEqual(today[:11], [0] * 11)
        self.assertEqual(today[11:], [1] * 13)
        self.assertEqual(heat["days"][1]["counts"], [1] * 24)

    def test_current_hour_counts_only_the_rest_of_it(self):
        start = datetime(2026, 11, 30, 10, 30, 0)
        heat = week_heat("*/15 * * * *", start)
        self.assertEqual(heat["days"][0]["counts"][10], 2)
        self.assertEqual(heat["days"][0]["counts"][11], 4)

    def test_run_on_the_exact_start_minute_counts(self):
        heat = week_heat("0 8 * * *", self.START)
        self.assertEqual(heat["days"][0]["counts"][8], 1)

    def test_every_minute_fills_the_week(self):
        heat = week_heat("* * * * *", datetime(2026, 11, 30, 0, 0, 0))
        self.assertEqual(heat["total"], 7 * 24 * 60)
        self.assertEqual(heat["busiest"], 60)
        self.assertEqual(heat["summary"], "10,080 runs in the next 7 days, up to 60 in a single hour.")
        self.assertEqual(set(heat["days"][3]["levels"]), {4})

    def test_levels_scale_from_one_to_four(self):
        heat = week_heat("0,30 9 * * *", self.START)
        self.assertEqual(heat["days"][1]["levels"][9], 4)
        heat = week_heat("0 9 * * *", self.START)
        self.assertEqual(heat["days"][1]["levels"][9], 4)
        self.assertEqual(heat["days"][1]["levels"][10], 0)

    def test_month_limit_is_respected(self):
        heat = week_heat("0 0 * JAN *", self.START)
        self.assertEqual(heat["total"], 0)
        self.assertEqual(heat["summary"], "No runs in the next 7 days.")

    def test_day_of_month_and_day_of_week_use_either_match(self):
        heat = week_heat("0 6 1 * 5", self.START)
        busy = [day["label"] for day in heat["days"] if day["counts"][6]]
        self.assertEqual(busy, ["Tue Dec 1", "Fri Dec 4"])

    def test_single_run_is_singular(self):
        heat = week_heat("0 9 4 12 *", self.START)
        self.assertEqual(heat["summary"], "1 run in the next 7 days.")

    def test_crosses_month_and_year_end(self):
        heat = week_heat("0 0 * * *", datetime(2026, 12, 29, 12, 0, 0))
        self.assertEqual(
            [day["label"] for day in heat["days"]],
            ["Tue Dec 29", "Wed Dec 30", "Thu Dec 31", "Fri Jan 1", "Sat Jan 2", "Sun Jan 3", "Mon Jan 4"],
        )

    def test_bad_input(self):
        with self.assertRaises(CronError):
            week_heat("60 * * * *", self.START)
        with self.assertRaises(CronError):
            week_heat("0 9 * * *", "now")

    def test_read_week_payload(self):
        payload = json.loads(read_week("0 9 * * 1-5", 2026, 11, 30, 8, 0, 0))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total"], 5)
        self.assertEqual(len(payload["days"]), 7)
        self.assertEqual(len(payload["days"][0]["levels"]), 24)

    def test_read_week_errors(self):
        payload = json.loads(read_week("60 * * * *", 2026, 11, 30, 0, 0, 0))
        self.assertEqual(
            payload, {"ok": False, "error": 'The minute field "60" is outside 0 to 59.'}
        )
        payload = json.loads(read_week("0 9 * * *", "x", 1, 1, 0, 0, 0))
        self.assertFalse(payload["ok"])


if __name__ == "__main__":
    unittest.main()
