"""Untimed activities and duration wording."""
import json
import tempfile
import unittest
from pathlib import Path

from test_io import college_row, reference_table, write_college
from test_planner import TEST_PROGRAM, plan_row, request, section, student, timetable, with_program

from massar_data.testing import using_input, write_input
from student_optimizer import load_university_timetable, parse_request, plan
from student_optimizer.adapters.catalog import untimed_section
from student_optimizer.adapters.university import NONE, write_university_timetable
from student_optimizer.core.explanations import days_count, duration


def with_activity(table, code, kind):
    table.activities[code] = untimed_section(code, f"نشاط {code}", kind)
    table.credits[code], table.names[code] = 3, f"نشاط {code}"
    if TEST_PROGRAM in table.programs:
        table.programs[TEST_PROGRAM][code] = plan_row(table, code)
    return table


class UntimedActivities(unittest.TestCase):
    def test_graduation_project_joins_timed_courses(self):
        table = with_activity(timetable(section("A", 1, 0, 500, 560),
                                        section("A", 2, 0, 600, 660)), "GP", "graduation_project")
        result = plan(table, request(["GP", "A"]))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["total_credits"], 6)
        for opt in result["options"]:
            project, = [s for s in opt["sections"] if s["code"] == "GP"]
            self.assertFalse(project["meetings"])
            self.assertEqual(len(opt["campus_days"]), 1)
        self.assertEqual(len(result["options"]), 1)

    def test_activity_is_never_part_of_a_conflict(self):
        table = with_activity(timetable(section("A", 1, 0, 500, 560),
                                        section("B", 1, 0, 530, 590)), "GP", "graduation_project")
        conflict = plan(table, request(["GP", "A", "B"]))["conflict"]
        self.assertEqual(sorted(conflict["courses"]), ["A", "B"])

    def test_field_training_alone_and_combined(self):
        table = with_activity(timetable(section("A", 1, 0, 500, 560)), "FT", "field_training")
        alone = plan(table, request(["FT"]))
        self.assertEqual(alone["status"], "ok")
        self.assertEqual(alone["options"][0]["campus_days"], [])
        self.assertIn("لا توجد محاضرات", alone["options"][0]["title"])
        combined = plan(table, request(["FT", "A"]))
        self.assertEqual(combined["status"], "infeasible")
        self.assertIn("التدريب وحده", combined["conflict"]["explanation"])

    def test_field_training_ignores_minimum_load(self):
        table = with_activity(timetable(section("A", 1, 0, 500, 560)), "FT", "field_training")
        strict = parse_request(student(["FT"], credit_limits={"min": 12, "max": 18}))
        self.assertEqual(plan(table, strict)["status"], "ok")

    def test_loader_reads_offered_activities_only(self):
        gp, ft, off = "0000001", "0000002", "0000003"  # graduation project, field training, not offered
        kinds = {gp: "graduation_project", ft: "field_training", off: "graduation_project"}
        courses = [dict(code=c, name=f"مادة {c}", credit_hours=3, kind=k, scheduled_by_college=True,
                        offered=True) for c, k in kinds.items()]
        untimed = {"من": NONE, "إلى": NONE, "الأيام": NONE, "القاعة": "لا يتطلب قاعة"}
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            # The college published the two activities as rows with no time; "off" has no row.
            write_college(work / "timetable.csv", [college_row(**{"رقم المادة": c, **untimed}) for c in (gp, ft)])
            with using_input(write_input(work / "input", courses=courses)):
                table = load_university_timetable(write_university_timetable(
                    work / "university.csv", college_timetable=work / "timetable.csv"))
        self.assertEqual(sorted(table.activities), [gp, ft])
        self.assertEqual(table.activities[gp].meetings, ())
        # write_input's plan CS holds every course.
        offered = plan(table, request([gp], program_id="CS"))
        self.assertEqual(offered["status"], "ok")
        missing = plan(table, request([off], program_id="CS"))
        self.assertEqual(missing["conflict"]["courses"], [off])


class PaceSettings(unittest.TestCase):
    def test_the_one_run_pace_overrides_the_student(self):
        row = student("A", difficulty="hard")
        self.assertEqual(parse_request(row).preferences[0].kind, "fewest_campus_days")
        req = parse_request(row, difficulty="medium")
        self.assertEqual((req.difficulty, req.preferences[0].kind), ("medium", "max_day_span"))
        # The student's own wishes come before those of the pace.
        self.assertEqual(parse_request(dict(row, preferred_days=[0])).preferences[0].days, (0,))

    def test_wishes_have_a_fixed_order_before_the_pace(self):
        req = parse_request(student("A", difficulty="medium", lunch_break={"start": "12:00", "end": "14:00"},
                                    time_window={"end": "15:00"}, preferred_days=[3, 1]))
        self.assertEqual([p.kind for p in req.preferences],
                         ["preferred_days", "time_window", "lunch_break",
                          "max_day_span", "fewest_campus_days", "short_gaps"])
        days, window, lunch = req.preferences[:3]
        self.assertEqual((days.days, window.start, window.end), ((1, 3), 0, 900))
        self.assertEqual((lunch.start, lunch.end, lunch.minutes), (720, 840, 30))

    def test_wrong_wishes_are_refused(self):
        for wrong in (dict(preferred_days=[7]), dict(preferred_days=None), dict(preferred_days=0),
                      dict(time_window={}), dict(time_window={"start": "14:00", "end": "09:00"}),
                      dict(time_window={"end": None}), dict(time_window=[]),
                      dict(lunch_break={"start": "12:00"}),
                      dict(lunch_break={"start": "12:00", "end": "12:20"}),  # Shorter than 30 minutes.
                      dict(preferences=[]), dict(days_off=[1]), dict(outside_hours=3)):  # Removed.
            with self.subTest(wrong), self.assertRaises(ValueError):
                parse_request(student("A", **wrong))


class Wording(unittest.TestCase):
    def test_duration_agreement(self):
        cases = {60: "ساعة واحدة", 120: "ساعتان", 180: "3 ساعات", 600: "10 ساعات",
                 660: "11 ساعة", 30: "30 دقيقة", 5: "5 دقائق", 270: "4 ساعات و30 دقيقة",
                 1: "دقيقة واحدة", 0: "0 دقيقة"}
        for minutes, words in cases.items():
            self.assertEqual(duration(minutes), words, minutes)

    def test_day_count_agreement(self):
        self.assertEqual([days_count(n) for n in (1, 2, 5, 11)],
                         ["يوم واحد", "يومان", "5 أيام", "11 يوماً"])

    def test_titles_use_words_not_clock(self):
        table = timetable(section("A", 1, 0, 480, 780))
        title = plan(table, request("A"))["options"][0]["title"]
        self.assertIn("5 ساعات", title)
        self.assertNotIn("05:00", title)


class RealGraduationProject(unittest.TestCase):
    def test_real_run_accepts_a_graduation_project(self):
        table = reference_table()
        projects = [c for c, s in table.activities.items() if s.kind == "graduation_project"]
        if not projects:
            self.skipTest("This published run offers no graduation project.")
        timed = next(c for c, ss in table.sections.items() if len(ss) > 1)
        table = with_program(table, [projects[0], timed])
        result = plan(table, request([projects[0], timed]))
        self.assertEqual(result["status"], "ok", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
