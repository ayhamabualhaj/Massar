"""Check solver decisions against small timetables with known alternatives."""
import unittest
from dataclasses import replace

from massar_data.testing import SETTINGS
from student_optimizer import parse_request, plan
from student_optimizer.core.checker import verify
from student_optimizer.core.request import Preference
from student_optimizer.models.timetable import Meeting, Section, Timetable

# The test study plan: every course a college requirement with no prerequisites.
TEST_PROGRAM, REQUIRED = "T", "كلية إجباري"


def section(code, number, day, start, end, building="IT"):
    return Section(f"{code}-{number}", code, f"مادة {code}", number, "lecture",
                   "in_person" if building else "online", (Meeting(day, start, end),),
                   building, building, None, 50)


def plan_row(table, code):
    """One course of the test study plan."""
    return dict(course_code=code, course_name=table.names[code], credit_hours=table.credits[code],
                category=REQUIRED, minimum_completed_hours=None, requirements=[])


def with_program(table, codes):
    """The table with the test study plan holding these courses, as college courses."""
    return replace(table, programs={**table.programs,
                                    TEST_PROGRAM: {c: plan_row(table, c) for c in codes}},
                   scheduling_scope=tuple(dict.fromkeys((*table.scheduling_scope, REQUIRED))),
                   course_types={c: t for c, t in table.course_types.items() if c not in codes})


def timetable(*sections):
    """A timetable of these sections (3 hours each) whose study plan holds all its courses."""
    groups = {}
    for s in sections:
        groups.setdefault(s.code, []).append(s)
    table = Timetable({k: tuple(v) for k, v in groups.items()},
                      dict.fromkeys(groups, 3), {s.code: s.name for s in sections})
    return with_program(table, groups)


def student(courses, **fields):
    """A new student of the test study plan (or ``program_id``) asking for these courses."""
    return {"program_id": TEST_PROGRAM, "previously_enrolled": [], **SETTINGS,
            "requested_courses": list(courses), **fields}


def request(courses, first="fewest_campus_days", second="short_gaps", **extra):
    """Ask for exactly these courses: the study plan holds no others the planner could add.

    A dict is a wish the student sends. A string is one of the pace's own kinds, which a student
    cannot send, put first to test it.
    """
    wishes = [dict(x) for x in (first, second) if isinstance(x, dict)]
    wishes = {x.pop("kind"): x["days"] if "days" in x else x for x in wishes}
    made = parse_request(student(courses, credit_limits={"min": 0, "max": 18}, **wishes, **extra))
    sent = iter(made.preferences)
    first_two = [Preference(x) if isinstance(x, str) else next(sent) for x in (first, second)]
    kinds = {p.kind for p in first_two}
    return replace(made, preferences=(*first_two, *(p for p in made.preferences if p.kind not in kinds)))


class HardRules(unittest.TestCase):
    def test_exactly_one_published_section_and_credit_limit(self):
        a = section("A", 1, 0, 500, 550)
        b = section("B", 1, 0, 550, 600)
        table = timetable(a, b)
        req = request("AB")
        verify(table, req, [a, b])
        for invalid in ([a], [a, b, b], [a, replace(b, number=9)]):
            with self.assertRaises(ValueError):
                verify(table, req, invalid)
        for limits in [(7, 18), (0, 5)]:
            req = replace(req, min_credits=limits[0], max_credits=limits[1])
            self.assertEqual(plan(table, req)["status"], "infeasible")
            with self.assertRaisesRegex(ValueError, "6"):
                verify(table, req, [a, b])

    def test_conflict_names_only_required_overlapping_pair(self):
        sections = [section("A", 1, 0, 500, 560), section("A", 2, 0, 515, 575),
                    section("B", 1, 0, 530, 570, None), section("C", 1, 2, 700, 760)]
        table = timetable(*sections)
        result = plan(table, request("CAB"))
        self.assertEqual(result["options"], [])
        self.assertEqual(set(result["conflict"]["courses"]), {"A", "B"})
        self.assertIn("تتداخل", result["conflict"]["explanation"])
        with self.assertRaisesRegex(ValueError, "تداخل"):
            verify(table, request("AB"), [sections[0], sections[2]])

    def test_three_courses_for_two_times_are_named_together(self):
        # A/B/C each have the same two possible times: any two fit, all three never do.
        table = timetable(*(section(c, i, 1, i * 60, i * 60 + 30)
                            for c in "ABC" for i in (1, 2)))
        triple = plan(table, request("ABC"))
        self.assertEqual(set(triple["conflict"]["courses"]), set("ABC"))

    def test_course_with_no_timed_sections_is_reported(self):
        table = timetable(section("A", 1, 0, 500, 560))
        table.credits["Z"], table.names["Z"] = 3, "غير مطروحة"
        table.programs[TEST_PROGRAM]["Z"] = plan_row(table, "Z")
        conflict = plan(table, request("AZ"))["conflict"]
        self.assertEqual(conflict["courses"], ["Z"])
        self.assertIn("لا توجد شعبة", conflict["explanation"])
        outside = plan(table, request("AX"))["conflict"]  # X is in no study plan.
        self.assertEqual(outside["courses"], ["X"])
        self.assertIn("خارج نطاق خطة التخصص", outside["explanation"])

    def test_online_has_no_campus_day(self):
        table = timetable(section("A", 1, 1, 600, 640, None))
        item = plan(table, request("A"))["options"][0]
        self.assertEqual(item["campus_days"], [])
        self.assertEqual(item["week"][0]["day"], 1)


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
        a = section("A", 1, 0, 500, 550, None)
        table = timetable(a, section("B", 1, 0, 550, 650), section("B", 2, 1, 600, 700))
        self.assert_rank_reversal(table, dict(kind="preferred_days", days=[0]), "lighter_days", 1)
        table = timetable(section("A", 1, 0, 500, 550), *table.sections["B"])
        self.assert_rank_reversal(table, "fewest_campus_days", "lighter_days", 1)
        self.assert_rank_reversal(table, "spread_demanding", "fewest_campus_days", 2,
                                  demanding=["A", "B"])

    def test_start_and_end_choices(self):
        table = timetable(section("A", 1, 0, 600, 650), section("B", 1, 0, 550, 590),
                          section("B", 2, 1, 690, 730))
        self.assert_rank_reversal(table, dict(kind="time_window", start=600),
                                 "fewest_campus_days", 2)
        self.assert_rank_reversal(table, dict(kind="time_window", end=680), "lighter_days", 1)

    def test_gaps_back_to_back_and_lunch(self):
        table = timetable(section("A", 1, 0, 650, 720), section("B", 1, 0, 720, 780),
                          section("B", 2, 0, 810, 870))
        self.assert_rank_reversal(table, "short_gaps", "fewer_back_to_back", 1)
        lunch = dict(kind="lunch_break", start=720, end=780, minutes=30)
        self.assert_rank_reversal(table, lunch, "short_gaps", 2)

    def test_unavoidable_day_and_multiday_section(self):
        a = section("A", 1, 0, 500, 550)
        a = replace(a, meetings=a.meetings + (Meeting(2, 500, 550),))
        b = section("B", 1, 2, 525, 575)
        table = timetable(a, b, section("B", 2, 1, 600, 650))
        result = plan(table, request("AB", {"kind": "preferred_days", "days": [1]}, "short_gaps"))
        item = result["options"][0]
        self.assertEqual(item["sections"][1]["number"], 2)
        self.assertIn("الأحد", item["preferences"][0]["explanation"])
        self.assertIn("الشعبة الوحيدة", item["preferences"][0]["explanation"])

    def test_lunch_must_be_contiguous(self):
        table = timetable(section("A", 1, 0, 735, 750), section("B", 1, 0, 765, 785))
        lunch = dict(kind="lunch_break", start=720, end=790, minutes=30)
        pref = plan(table, request("AB", lunch, "short_gaps"))["options"][0]["preferences"][0]
        self.assertEqual(pref["penalty"], 1)
        self.assertIn("استراحة", pref["explanation"])

    def test_pace_selects_one_schedule_with_the_same_courses(self):
        table = timetable(section("A", 1, 0, 540, 660),
                          section("B", 1, 0, 660, 780), section("B", 2, 1, 540, 660),
                          section("C", 1, 0, 780, 900), section("C", 2, 1, 660, 780),
                          section("C", 3, 2, 540, 660))
        row = student("ABC", credit_limits={"min": 0, "max": 18})
        for level, days in [("easy", 3), ("medium", 2), ("hard", 1)]:
            with self.subTest(level=level):
                req = parse_request({**row, "difficulty": level})
                result = plan(table, req)
                item, = result["options"]
                self.assertEqual(result["difficulty"], level)
                self.assertEqual(len(item["campus_days"]), days)
                self.assertEqual([s["code"] for s in item["sections"]], list("ABC"))

    def test_personal_priorities_take_precedence_over_pace(self):
        table = timetable(section("A", 1, 0, 540, 600),
                          section("B", 1, 0, 600, 660), section("B", 2, 1, 540, 600))
        row = student("AB",
                      preferred_days=[0, 1], time_window={"start": 480, "end": 600},
                      lunch_break={"start": 720, "end": 780})
        req = parse_request({**row, "difficulty": "hard", "credit_limits": {"min": 0, "max": 18}})
        schedule, = plan(table, req)["options"]
        self.assertEqual(schedule["campus_days"], [0, 1])
        prefs = schedule["preferences"]
        self.assertTrue(all(p["met"] for p in prefs[:3]))
        self.assertFalse(prefs[3]["met"])
        self.assertIn("أولوية", prefs[3]["explanation"])
