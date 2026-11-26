"""Untimed activities, comparisons with option 1, duration wording and default discovery."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from student_planner import load_timetable, parse_request, plan
from student_planner.explanations import days_count, duration
from student_planner.loader import default_run, untimed_section

from test_io import published_run, write
from test_planner import request, section, timetable


def with_activity(table, code, kind):
    table.activities[code] = untimed_section(code, f"نشاط {code}", kind)
    table.credits[code], table.names[code] = 3, f"نشاط {code}"
    return table


class UntimedActivities(unittest.TestCase):
    def test_graduation_project_joins_timed_courses(self):
        table = with_activity(timetable(section("A", 1, 1, 500, 560),
                                        section("A", 2, 1, 600, 660)), "GP", "graduation_project")
        result = plan(table, request(["GP", "A"]))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["total_credits"], 6)
        for opt in result["options"]:
            project, = [s for s in opt["sections"] if s["code"] == "GP"]
            self.assertFalse(project["meetings"])
            self.assertEqual(len(opt["campus_days"]), 1)
        # Swapping nothing but the project never makes a "different" option.
        self.assertEqual(len(result["options"]), 1)

    def test_activity_is_never_part_of_a_conflict(self):
        table = with_activity(timetable(section("A", 1, 1, 500, 560),
                                        section("B", 1, 1, 530, 590)), "GP", "graduation_project")
        conflict = plan(table, request(["GP", "A", "B"]))["conflict"]
        self.assertEqual(sorted(conflict["courses"]), ["A", "B"])

    def test_field_training_alone_and_combined(self):
        table = with_activity(timetable(section("A", 1, 1, 500, 560)), "FT", "field_training")
        alone = plan(table, request(["FT"]))
        self.assertEqual(alone["status"], "ok")
        self.assertEqual(alone["options"][0]["campus_days"], [])
        self.assertIn("لا توجد محاضرات", alone["options"][0]["title"])
        with self.assertRaisesRegex(ValueError, "التدريب الميداني"):
            plan(table, request(["FT", "A"]))

    def test_field_training_ignores_minimum_load(self):
        table = with_activity(timetable(section("A", 1, 1, 500, 560)), "FT", "field_training")
        strict = parse_request(dict(courses=["FT"], credit_limits={"min": 12, "max": 18},
                                    preferences=[{"kind": "fewest_campus_days"},
                                                 {"kind": "short_gaps"}]))
        self.assertEqual(plan(table, strict)["status"], "ok")

    def test_loader_reads_offered_activities_only(self):
        with tempfile.TemporaryDirectory() as temporary:
            college = Path(temporary)
            (college / "settings/teachers").mkdir(parents=True)
            (college / "course_requirements").mkdir()
            write(college / "course_requirements/five_majors_degree_plans.json", {"records": [
                dict(course_code=c, course_name=f"مادة {c}", credit_hours=3)
                for c in ("GP", "FT", "OFF")]})
            (college / "settings/rooms.csv").write_text("room_id,room_name\n")
            (college / "settings/teachers/teachers.csv").write_text("teacher_id,teacher_name\n")
            write(college / "settings/operations.json", {"travel_minutes": {}})
            write(college / "settings/course_types.json", {
                "GP": "graduation_project", "FT": "field_training", "OFF": "graduation_project"})
            write(college / "result.json", dict(
                validation={"valid": True}, planned_sections=[], assignments=[],
                section_plan={"unplanned_section_ids": ["GP_room_free_1", "FT_room_free"]}))
            table = load_timetable(college / "result.json", college)
        self.assertEqual(sorted(table.activities), ["FT", "GP"])
        self.assertEqual(table.activities["GP"].meetings, ())
        offered = plan(table, request(["GP"]))
        self.assertEqual(offered["status"], "ok")
        missing = plan(table, request(["OFF"]))
        self.assertEqual(missing["conflict"]["courses"], ["OFF"])


class ComparedWithOptionOne(unittest.TestCase):
    def assessments(self, table, courses, first, second):
        options = plan(table, request(courses, first, second, demanding=["A", "B"]))["options"]
        return options, [{p["kind"]: p for p in opt["preferences"]} for opt in options]

    def test_tie_and_worse_on_second_preference(self):
        # One campus day forces A and B together on Monday; A on Tuesday would split them.
        table = timetable(section("A", 1, 1, 480, 540), section("A", 2, 1, 600, 660),
                          section("A", 3, 2, 480, 540),
                          section("B", 1, 1, 540, 600), section("B", 2, 1, 720, 780))
        options, prefs = self.assessments(table, "AB", "fewest_campus_days", "spread_demanding")
        self.assertGreater(len(options), 1)
        second = prefs[1]["spread_demanding"]
        self.assertEqual(second["compared_to_option_1"], "same")
        self.assertIn("مماثل للخيار 1", second["explanation"])
        self.assertNotIn("يتوافر اختيار آخر", second["explanation"])
        self.assertIn("يتطلب التنازل", prefs[0]["spread_demanding"]["explanation"])

        options, prefs = self.assessments(table, "AB", "fewest_campus_days", "short_gaps")
        gaps = prefs[1]["short_gaps"]
        self.assertEqual(gaps["compared_to_option_1"], "worse")
        self.assertIn("الخيار 1 أفضل", gaps["explanation"])

    def test_option_worse_on_first_preference_is_flagged(self):
        # Only one schedule fits a single day; the alternative needs two.
        table = timetable(section("A", 1, 1, 480, 540), section("A", 2, 2, 480, 540),
                          section("B", 1, 1, 600, 660), section("B", 2, 2, 700, 760))
        options = plan(table, request("AB", "fewest_campus_days", "short_gaps"))["options"]
        self.assertFalse(options[0]["worse_on_first_preference"])
        flagged = [o for o in options[1:] if o["worse_on_first_preference"]]
        self.assertTrue(flagged)
        self.assertTrue(flagged[0]["title"].startswith("أقل توافقاً مع تفضيلك الأول"))
        self.assertIn("بدلاً من يوم واحد", flagged[0]["title"])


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
        table = timetable(section("A", 1, 1, 480, 780))
        title = plan(table, request("A"))["options"][0]["title"]
        self.assertIn("5 ساعات", title)
        self.assertNotIn("05:00", title)


class DefaultRun(unittest.TestCase):
    def test_finds_masar_state_for_the_college_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            state, college = Path(temporary) / "state", Path(temporary) / "college"
            college.mkdir()
            key = hashlib.sha256(os.fsencode(college.resolve())).hexdigest()[:16]
            published = state / "masar" / key / "masar_v2_output"
            env = {k: v for k, v in os.environ.items()
                   if k not in {"MASAR_STUDENT_RUN", "MASAR_STATE_DIR"}}
            with patch.dict(os.environ, dict(env, XDG_STATE_HOME=str(state)), clear=True):
                with self.assertRaisesRegex(ValueError, "college_optimizer/main.py"):
                    default_run(college)
                published.mkdir(parents=True)
                (published / "PUBLISHED_RUN.txt").write_text("one\n")
                self.assertEqual(default_run(college), published.resolve())
                official = published.parent / "masar_official_output"
                official.mkdir()
                (official / "PUBLISHED_RUN.txt").write_text("two\n")
                self.assertEqual(default_run(college), official.resolve())


class RealGraduationProject(unittest.TestCase):
    def test_real_run_accepts_a_graduation_project(self):
        table = load_timetable(published_run())
        projects = [c for c, s in table.activities.items() if s.kind == "graduation_project"]
        if not projects:
            self.skipTest("This published run offers no graduation project.")
        timed = next(c for c, ss in table.sections.items() if len(ss) > 1)
        result = plan(table, request([projects[0], timed]))
        self.assertEqual(result["status"], "ok", json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
