"""Offline tests: run with `python -m unittest discover tests` (no network, no API key)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from checks import run_checks  # noqa: E402

EVENT = {"title": "US CPI", "time_et": "8:30 AM", "time_gmt": "13:30", "day_label": "Thursday Dec 10",
         "releases": [{"name": "Inflation Rate YoY", "forecast": "3.7%", "previous": "", "reference": "Nov", "time_utc": "13:30"}]}
BRIEF = {"facts": [{"fact": "Payrolls shrank by 6,000 in November", "quote": "shrank by 6,000"}]}


class Checks(unittest.TestCase):
    def test_unsourced_number_is_flagged(self):
        c = {"preview_post": "CPI at 8:30 AM ET. Forecast 3.7%. Gold could test $4,100.",
             "reaction_posts": {k: "CPI {ACTUAL}" for k in ("above", "inline", "below")}}
        found = [i for i in run_checks("x_posts", c, EVENT, BRIEF) if i["check"] == "unsourced_number"]
        self.assertEqual([i["detail"].split()[0] for i in found], ["4100"])

    def test_advice_language_is_flagged(self):
        c = {"preview_post": "Buy gold before CPI.", "reaction_posts": {k: "{ACTUAL}" for k in ("above", "inline", "below")}}
        self.assertTrue(any(i["check"] == "banned_phrase" for i in run_checks("x_posts", c, EVENT, BRIEF)))

    def test_missing_actual_slot(self):
        c = {"preview_post": "CPI today.", "reaction_posts": {"above": "Hot print", "inline": "{ACTUAL}", "below": "{ACTUAL}"}}
        self.assertTrue(any(i["check"] == "placeholder" for i in run_checks("x_posts", c, EVENT, BRIEF)))


    def test_same_day_words_on_an_earlier_day(self):
        c = {"title": "t", "beats": [{"time": "0-3s", "say": "The Fed decides today, in a few hours."}], "caption": "", "hashtags": []}
        found = [i for i in run_checks("video_script", c, EVENT, BRIEF, {"same_day": False, "hours_before": 26}) if i["check"] == "timing"]
        self.assertEqual(len(found), 2)


if __name__ == "__main__":
    unittest.main()
