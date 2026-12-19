"""Exercise reference-file joins, private CLI output, and a real published run."""
import csv
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from massar_data.testing import using_input, write_input
from student_optimizer import load_timetable, parse_request, plan
from student_optimizer.adapters.loader import DEFAULT_COLLEGE, default_run
from student_optimizer.cli.main import main
from student_optimizer.core.checker import verify

PROJECT = Path(__file__).resolve().parents[1]
LAB = dict(code="0000001", name="مختبر", credit_hours=1, kind="lab", scheduled_by_college=True, offered=True)
ROOM = dict(room_id="r1", name="مختبر الحاسوب", type="computer_lab", capacity=30)
TEACHER = dict(teacher_id="t1", name="مدرس تجريبي", active=True, rank="مدرس")


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def published_run():
    if configured := os.environ.get("MASSAR_STUDENT_RUN"):
        return Path(configured)
    try:
        return default_run()
    except ValueError:
        return DEFAULT_COLLEGE / "extra information/college_output/result.json"


class InputAndOutput(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.college = self.work / "college"
        self.settings = self.college / "settings"
        self.settings.mkdir(parents=True)
        self.input = self.work / "input"
        self.write_input([LAB])
        self.enterContext(using_input(self.input))
        self.public = self.work / "published"
        self.run = self.public / "runs" / "one"
        self.run.mkdir(parents=True)
        (self.public / "PUBLISHED_RUN.txt").write_text("one\n")
        self.event = dict(event_id="s1", room_id="r1", teacher_id="t1",
                          meetings=[dict(day=1, start=500, end=560)])
        self.section = dict(id="s1", name_ar="مختبر", status="scheduled", delivery="in_person",
                            course_code="0000001", students=12, section_number=1)
        self.result = dict(validation={"valid": True}, planned_sections=[self.section],
                           assignments=[self.event])
        write(self.run / "result.json", self.result)
        self.row = dict(courses=["0000001"], credit_limits={"min": 0, "max": 2},
                        preferences=[{"kind": "fewest_campus_days"}, {"kind": "short_gaps"}])

    def write_input(self, courses, programs=None):
        """The university data of this test: the courses, one room and one teacher."""
        write_input(self.input, courses=courses, programs=programs, rooms=[ROOM], teachers=[TEACHER])

    def test_publication_resolution_and_join(self):
        for path in [self.public, self.run, self.run / "result.json"]:
            table = load_timetable(path)
            s, = table.sections["0000001"]
            self.assertEqual((s.building, s.planned_size, s.kind), ("it_college", 12, "lab"))
            self.assertEqual((s.teacher_name, s.room_name), ("مدرس تجريبي", "مختبر الحاسوب"))
        (self.public / "PUBLISHED_RUN.txt").write_text("../one")
        with self.assertRaises(ValueError):
            load_timetable(self.public)

    def test_external_building_and_online_contract(self):
        self.event["room_id"] = "ExternalRoom"
        self.section["teaching_location"] = "outside_it"
        for expected in ["outside_it", None]:
            if expected is None:
                self.section["delivery"] = "online"
                self.event["room_id"] = None
            write(self.run / "result.json", self.result)
            s, = load_timetable(self.run).sections["0000001"]
            self.assertEqual(s.building, expected)
            self.assertEqual(len(s.meetings), 1)

    def test_all_seven_weekdays_across_publications_preferences_and_exports(self):
        from student_optimizer.adapters.table import write_table

        expected = ["أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت"]
        request = parse_request(dict(self.row, preferences=[{"kind": "days_off", "days": [1]}]))
        for numbering, source_days in [(None, [7, 1, 2, 3, 4, 5, 6]),
                                       ("sunday_first", range(1, 8))]:
            # Distinct times identify the real weekday even when labels and sort order change.
            self.event["meetings"] = [dict(day=day, start=480 + i * 60, end=540 + i * 60)
                                      for i, day in enumerate(source_days)]
            source = self.result if numbering is None else dict(self.result, day_numbering=numbering)
            write(self.run / "result.json", source)
            result = plan(load_timetable(self.run), request)
            schedule, = result["options"]
            week = schedule["week"]
            self.assertEqual(schedule["campus_days"], list(range(1, 8)))
            self.assertEqual([(m["day"], m["start"]) for m in week],
                             [(d, 480 + (d - 1) * 60) for d in range(1, 8)])
            self.assertEqual(list(schedule["sections"][0]["meetings"]), [
                {"day": m["day"], "start": m["start"], "end": m["end"]} for m in week])
            self.assertIn("الأحد", schedule["preferences"][0]["explanation"])
            stream = io.StringIO()
            write_table(stream, result)
            stream.seek(0)
            *rows, total = csv.DictReader(stream)
            # One section meeting at seven different times: one row per time.
            self.assertEqual([r["الايام"] for r in rows], expected)
            self.assertIn("مجموع ساعات الفصل", total["المادة"])

    def test_refuse_invalid_validation_missing_assignments_or_malformed_meetings(self):
        for valid in [False, "true", 1]:
            write(self.run / "result.json", dict(self.result, validation={"valid": valid}))
            with self.assertRaises(ValueError):
                load_timetable(self.run)
        write(self.run / "result.json", dict(self.result, assignments=[]))
        with self.assertRaises(ValueError):
            load_timetable(self.run)
        self.event["meetings"][0]["end"] = 490
        write(self.run / "result.json", self.result)
        with self.assertRaises(ValueError):
            load_timetable(self.run)

    def test_invalid_requests(self):
        for changes in [dict(courses=[1]), dict(courses=["0000001", "0000001"]),
                        dict(demanding=["0000002"]), dict(difficulty="advanced"),
                        dict(preferences={"kind": "short_gaps"}),
                        dict(preferences=[{"kind": "short_gaps"}] * 2),
                        dict(credit_limits={"min": False, "max": 2})]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse_request(dict(self.row, **changes))

    def test_cli_outputs_and_permissions(self):
        args = [sys.executable, "-m", "student_optimizer", "--run", str(self.public),
                "--college", str(self.college), "--request", "request.json",
                "--output", "options.json"]
        env = dict(os.environ, PYTHONPATH=str(PROJECT))
        for row, status, code in [(self.row, "ok", 0), ({}, "invalid", 2)]:
            write(self.work / "request.json", row)
            proc = subprocess.run(args, cwd=self.work, env=env, text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            output = self.work / "options.json"
            self.assertEqual(json.loads(output.read_text())["status"], status)
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            if code == 0:
                self.assertIn("جدولك", proc.stdout)
        self.result["planned_sections"] = []
        write(self.run / "result.json", self.result)
        write(self.work / "request.json", self.row)
        proc = subprocess.run(args, cwd=self.work, env=env, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("مختبر", proc.stdout)

    def test_default_csv_table_and_failed_request(self):
        self.write_input([LAB, dict(code="0000002", name="مشروع", credit_hours=1, kind="graduation_project",
                                    scheduled_by_college=True, offered=True)])
        self.result["section_plan"] = {"unplanned_section_ids": ["0000002_room_free_1"]}
        later = dict(self.section, id="s2", section_number=2, delivery="online")
        self.result["planned_sections"].append(later)
        self.result["assignments"].append(dict(self.event, event_id="s2", room_id=None,
                                              meetings=[dict(day=7, start=600, end=660)]))
        write(self.run / "result.json", self.result)
        row = dict(self.row, courses=["0000001", "0000002"])
        source = self.work / "request.json"
        args = ["--run", str(self.public), "--request", str(source), "--college", str(self.college)]
        path = self.work / "student_output/schedule.csv"
        # Leftovers from other students or older layouts are removed by a default run.
        (self.work / "output/students").mkdir(parents=True)
        (self.work / "output/students/other.csv").write_text("x")
        (self.work / "output/schedules.csv").write_text("x")
        (self.work / "output/student schedule").mkdir()
        (self.work / "output/student schedule/schedule.csv").write_text("x")
        (self.work / "output/course_requests.json").write_text("x")
        path.parent.mkdir(parents=True)
        # The demand and the check share this folder: a planner run must leave them alone.
        (path.parent / "course_requests.json").write_text("x")
        (path.parent / "timetable_check.csv").write_text("x")
        for request, expected in [(row, 0), ({}, 2), (row, 1)]:
            if expected == 1:
                write(self.run / "result.json", dict(self.result, planned_sections=[]))
            write(source, request)
            with patch("student_optimizer.cli.main.STUDENT_DIR", self.work), \
                    patch("student_optimizer.cli.main.STUDENT_OUTPUT", path.parent), redirect_stdout(io.StringIO()):
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(main(args), expected)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(sorted(p.name for p in (self.work / "output").iterdir()), ["eligible_courses.csv"])
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()),
                             ["course_requests.json", "schedule.csv", "timetable_check.csv"])
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if expected:
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0]["التفاصيل"])
                continue
            self.assertNotIn("الخيار", rows[0])
            self.assertIn("2", rows.pop()["المادة"])  # Closing total row.
            self.assertEqual([r["رقم المادة"] for r in rows], ["0000001", "0000002"])
            self.assertEqual((rows[0]["الايام"], rows[0]["القاعة"]), ("أحد", "Online"))
            self.assertEqual((rows[0]["من"], rows[0]["الى"]), ("10:00", "11:00"))
            self.assertEqual((rows[1]["الايام"], rows[1]["من"]), ("-", "-"))

    def test_eligibility_csv_with_and_without_a_feasible_schedule(self):
        courses = [dict(code=c, name=n, credit_hours=1, scheduled_by_college=True, offered=True) for c, n in
                   [("0000001", "مختبر"), ("0000002", "محاضرة"), ("0000003", "مادة غير مطروحة")]]
        plan = [dict(code=c["code"], category="كلية إجباري") for c in courses]
        plan[0]["prerequisites"] = [dict(code="0000002", concurrent_allowed=True)]
        self.write_input(courses, [dict(program_id="CS", name="علم الحاسوب", plan_year=2026,
                                          major_elective_credits=9, university_elective_credits=9, courses=plan)])
        self.result["planned_sections"].append(dict(self.section, id="s2", course_code="0000002"))
        self.result["assignments"].append(dict(self.event, event_id="s2"))
        write(self.run / "result.json", self.result)
        source = self.work / "request.json"
        args = ["--run", str(self.public), "--college", str(self.college), "--request", str(source)]
        profile = dict(program_id="CS", previously_enrolled=[], credit_limits={"min": 1, "max": 1})
        path = self.work / "output/eligible_courses.csv"
        for row, status in [(profile, 0), (dict(profile, requested_courses=["0000001"]), 1), ({}, 2)]:
            write(source, row)
            with patch("student_optimizer.cli.main.STUDENT_DIR", self.work), \
                    patch("student_optimizer.cli.main.STUDENT_OUTPUT", self.work / "student_output"), \
                    redirect_stdout(io.StringIO()):
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(main(args), status)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if status == 2:
                self.assertEqual(list(rows[0]), ["الحالة"])
                continue
            self.assertEqual([r["رقم المادة"] for r in rows], ["0000001", "0000002"])
            self.assertEqual(rows[0]["مواد يجب تسجيلها معها"], "محاضرة (0000002)")
            self.assertEqual(rows[0]["ضمن الجدول المقترح"], "لا")
            self.assertEqual(rows[1]["ضمن الجدول المقترح"], "نعم" if status == 0 else "لا")

    def test_pre_run_settings_file_and_one_run_override(self):
        settings = self.work / "pace.json"
        source, output = self.work / "request.json", self.work / "result.json"
        write(source, {"courses": ["0000001"]})
        write(settings, {"difficulty": "hard", "credit_limits": {"min": 0, "max": 3},
                         "preferences": [{"kind": "time_window", "start": "08:00"},
                                         {"kind": "days_off", "days": [2]}]})
        args = ["--run", str(self.public), "--college", str(self.college), "--request", str(source),
                "--settings", str(settings), "--output", str(output)]
        for extra, level in [([], "hard"), (["--difficulty", "easy"], "easy")]:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(args + extra), 0)
            result = json.loads(output.read_text())
            self.assertEqual(result["difficulty"], level)
            item, = result["options"]
            prefs = item["preferences"]
            self.assertEqual([p["kind"] for p in prefs[:2]], ["time_window", "days_off"])
            self.assertTrue(prefs[0]["met"])
            self.assertFalse(prefs[1]["met"])
        write(settings, {"difficulty": "unknown"})
        with patch("student_optimizer.cli.main.plan") as solver:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 2)
            solver.assert_not_called()
        self.assertEqual(json.loads(output.read_text())["status"], "invalid")


class PublishedTimetable(unittest.TestCase):
    def test_real_published_schedule_end_to_end(self):
        table = load_timetable(published_run())
        multiples = [c for c, ss in table.sections.items() if len(ss) > 1]
        self.assertTrue(multiples)
        self.assertTrue(any(s.kind == "lab" for ss in table.sections.values() for s in ss))
        self.assertTrue(any(s.delivery == "online" for ss in table.sections.values() for s in ss))
        # Use actual candidates; the particular offered codes may change next term.
        preferences = [{"kind": "lighter_days"}, {"kind": "short_gaps"}]
        for courses in combinations(multiples, 2):
            req = parse_request(dict(courses=list(courses), credit_limits={"min": 0, "max": 18},
                                     preferences=preferences))
            result = plan(table, req)
            if result["options"]:
                break
        self.assertTrue(result["options"])
        for opt in result["options"]:
            ids = {row["id"] for row in opt["sections"]}
            sections = [s for c in courses for s in table.sections[c] if s.id in ids]
            verify(table, req, sections)
            self.assertEqual(len(sections), len(courses))
