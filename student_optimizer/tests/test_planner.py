"""Check solver decisions against small timetables with known alternatives."""
import unittest
from dataclasses import replace
from unittest.mock import Mock

from student_planner import parse_request, plan
from student_planner.core.checker import verify
from student_planner.core.solver import Selection, smallest_conflict
from student_planner.models.timetable import Meeting, Section, Timetable


def section(code, number, day, start, end, building="IT"):
    return Section(f"{code}-{number}", code, f"مادة {code}", number, "lecture",
                   "in_person" if building else "online", (Meeting(day, start, end),),
                   building, building, building, None, None, 50)


def timetable(*sections, travel=None):
    groups = {}
    for s in sections:
        groups.setdefault(s.code, []).append(s)
    return Timetable({k: tuple(v) for k, v in groups.items()},
                     dict.fromkeys(groups, 3), {s.code: s.name for s in sections}, travel or {})


def request(courses, first="fewest_campus_days", second="short_gaps", **extra):
    prefs = [dict(kind=x) if isinstance(x, str) else x for x in (first, second)]
    return parse_request(dict(courses=list(courses), credit_limits={"min": 0, "max": 18},
                              preferences=prefs, **extra))


class HardRules(unittest.TestCase):
    def test_exactly_one_published_section_and_credit_limit(self):
        a = section("A", 1, 1, 500, 550)
        b = section("B", 1, 1, 550, 600)
        table = timetable(a, b)
        req = request("AB")
        verify(table, req, [a, b])
        for invalid in ([a], [a, b, b], [a, replace(b, number=9)]):
            with self.assertRaises(ValueError):
                verify(table, req, invalid)
        for limits in [(7, 18), (0, 5)]:
            req = replace(req, min_credits=limits[0], max_credits=limits[1])
            with self.assertRaisesRegex(ValueError, "6"):
                plan(table, req)
            with self.assertRaises(ValueError):
                verify(table, req, [a, b])

    def test_conflict_names_only_required_overlapping_pair(self):
        sections = [section("A", 1, 1, 500, 560), section("A", 2, 1, 515, 575),
                    section("B", 1, 1, 530, 570, None), section("C", 1, 3, 700, 760)]
        table = timetable(*sections)
        result = plan(table, request("CAB"))
        self.assertEqual(result["options"], [])
        self.assertEqual(set(result["conflict"]["courses"]), {"A", "B"})
        self.assertIn("تتداخل", result["conflict"]["explanation"])
        with self.assertRaisesRegex(ValueError, "تداخل"):
            verify(table, request("AB"), [sections[0], sections[2]])

    def test_smallest_conflict_can_lie_outside_returned_core(self):
        # A/B/C each have two possible times. D/E already conflict on their own.
        table = timetable(*(section(c, i, 1, i * 60, i * 60 + 30)
                            for c in "ABC" for i in (1, 2)),
                          *(section(c, 1, 2, 300, 360) for c in "DE"))
        full = Selection(table, "ABCDE")
        core = [i for i, code in full.assumptions.items() if code in "ABC"]
        solver = Mock()
        solver.sufficient_assumptions_for_infeasibility.return_value = core
        self.assertEqual(set(smallest_conflict(table, "ABCDE", full, solver)), set("DE"))
        triple = plan(table, request("ABC"))
        self.assertEqual(set(triple["conflict"]["courses"]), set("ABC"))

    def test_course_with_no_timed_sections_is_reported(self):
        table = timetable(section("A", 1, 1, 500, 560))
        table.credits["Z"], table.names["Z"] = 3, "غير مطروحة"
        conflict = plan(table, request("AZ"))["conflict"]
        self.assertEqual(conflict["courses"], ["Z"])
        self.assertIn("لا توجد شعبة", conflict["explanation"])
        with self.assertRaisesRegex(ValueError, "X"):
            plan(table, request("AX"))

    def test_directional_travel_and_exact_boundary(self):
        a = section("A", 1, 1, 500, 560, "West")
        b = section("B", 1, 1, 570, 630, "East")
        req = request("AB")
        table = timetable(a, b, travel={("West", "East"): 11})
        result = plan(table, req)
        self.assertIn("التنقل", result["conflict"]["explanation"])
        with self.assertRaisesRegex(ValueError, "تنقل"):
            verify(table, req, [a, b])
        for travel in [{("East", "West"): 60}, {("West", "East"): 10}]:
            self.assertEqual(plan(timetable(a, b, travel=travel), req)["status"], "ok")

    def test_travel_only_between_consecutive_physical_stops(self):
        a = section("A", 1, 1, 500, 550, "West")
        b = section("B", 1, 1, 555, 580, "Middle")
        c = section("C", 1, 1, 590, 620, "East")
        travel = {("West", "East"): 60, ("West", "Middle"): 5, ("Middle", "East"): 10}
        self.assertEqual(plan(timetable(a, b, c, travel=travel), request("ABC"))["status"], "ok")
        online = replace(b, delivery="online", building=None, room_name=None, room_id=None)
        table = timetable(a, online, c, travel=travel)
        with self.assertRaisesRegex(ValueError, "تنقل"):
            verify(table, request("ABC"), [a, online, c])
        self.assertFalse(plan(table, request("ABC"))["options"])

    def test_online_has_no_campus_day_or_travel_leg(self):
        table = timetable(section("A", 1, 2, 600, 640, None))
        item = plan(table, request("A"))["options"][0]
        self.assertEqual(item["campus_days"], [])
        self.assertEqual(item["week"][0]["day"], 2)


class Preferences(unittest.TestCase):
    def assert_rank_reversal(self, table, first, second, expected, **extra):
        """Swapping the top preference must flip the chosen B section."""
        for prefs, number in [((first, second), expected), ((second, first), 3 - expected)]:
            item = plan(table, request("AB", *prefs, **extra))["options"][0]
            self.assertEqual(item["sections"][1]["number"], number)
            self.assertTrue(item["preferences"][0]["met"])
            self.assertFalse(item["preferences"][1]["met"])
            self.assertTrue(item["preferences"][1]["explanation"])

    def test_day_choices_and_compactness(self):
        a = section("A", 1, 1, 500, 550, None)
        table = timetable(a, section("B", 1, 1, 550, 650), section("B", 2, 2, 600, 700))
        for preference in [dict(kind="preferred_days", days=[1]), dict(kind="days_off", days=[2])]:
            self.assert_rank_reversal(table, preference, "lighter_days", 1)
        table = timetable(section("A", 1, 1, 500, 550), *table.sections["B"])
        self.assert_rank_reversal(table, "fewest_campus_days", "lighter_days", 1)
        self.assert_rank_reversal(table, "spread_demanding", "fewest_campus_days", 2,
                                  demanding=["A", "B"])

    def test_start_and_end_choices(self):
        table = timetable(section("A", 1, 1, 600, 650), section("B", 1, 1, 550, 590),
                          section("B", 2, 2, 690, 730))
        self.assert_rank_reversal(table, dict(kind="time_window", start=600),
                                 "fewest_campus_days", 2)
        self.assert_rank_reversal(table, dict(kind="time_window", end=680), "lighter_days", 1)

    def test_gaps_back_to_back_and_lunch(self):
        table = timetable(section("A", 1, 1, 650, 720), section("B", 1, 1, 720, 780),
                          section("B", 2, 1, 810, 870))
        self.assert_rank_reversal(table, "short_gaps", "fewer_back_to_back", 1)
        lunch = dict(kind="lunch_break", start=720, end=780, minutes=30)
        self.assert_rank_reversal(table, lunch, "short_gaps", 2)

    def test_unavoidable_day_and_multiday_section(self):
        a = section("A", 1, 1, 500, 550)
        a = replace(a, meetings=a.meetings + (Meeting(3, 500, 550),))
        b = section("B", 1, 3, 525, 575)
        table = timetable(a, b, section("B", 2, 2, 600, 650))
        result = plan(table, request("AB", {"kind": "days_off", "days": [1]}, "short_gaps"))
        item = result["options"][0]
        self.assertEqual(item["sections"][1]["number"], 2)
        self.assertIn("الأحد", item["preferences"][0]["explanation"])
        self.assertIn("الشعبة الوحيدة", item["preferences"][0]["explanation"])

    def test_lunch_must_be_contiguous(self):
        table = timetable(section("A", 1, 1, 735, 750), section("B", 1, 1, 765, 785))
        lunch = dict(kind="lunch_break", start=720, end=790, minutes=30)
        pref = plan(table, request("AB", lunch, "short_gaps"))["options"][0]["preferences"][0]
        self.assertEqual(pref["penalty"], 1)
        self.assertIn("استراحة", pref["explanation"])

    def test_pace_selects_one_schedule_with_the_same_courses(self):
        table = timetable(section("A", 1, 1, 540, 660),
                          section("B", 1, 1, 660, 780), section("B", 2, 2, 540, 660),
                          section("C", 1, 1, 780, 900), section("C", 2, 2, 660, 780),
                          section("C", 3, 3, 540, 660))
        row = dict(courses=list("ABC"), credit_limits={"min": 0, "max": 18})
        for level, days in [("easy", 3), ("medium", 2), ("hard", 1)]:
            with self.subTest(level=level):
                req = parse_request(row, {"difficulty": level})
                result = plan(table, req)
                item, = result["options"]
                self.assertEqual(result["difficulty"], level)
                self.assertEqual(len(item["campus_days"]), days)
                self.assertEqual([s["code"] for s in item["sections"]], list("ABC"))

    def test_personal_priorities_take_precedence_over_pace(self):
        table = timetable(section("A", 1, 1, 540, 600),
                          section("B", 1, 1, 600, 660), section("B", 2, 2, 540, 600))
        row = dict(courses=["A", "B"], demanding=["A", "B"],
                   preferences=[{"kind": "lunch_break", "start": 720, "end": 780},
                                {"kind": "time_window", "start": 480},
                                {"kind": "spread_demanding"}])
        req = parse_request(row, {"difficulty": "hard", "credit_limits": {"min": 0, "max": 18}})
        schedule, = plan(table, req)["options"]
        self.assertEqual(schedule["campus_days"], [1, 2])
        prefs = schedule["preferences"]
        self.assertTrue(all(p["met"] for p in prefs[:3]))
        self.assertFalse(prefs[3]["met"])
        self.assertIn("أولوية", prefs[3]["explanation"])
