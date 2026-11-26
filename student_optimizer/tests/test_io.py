"""Exercise reference-file joins, private CLI output, and a real published run."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from itertools import combinations
from pathlib import Path

from student_planner import load_timetable, parse_request, plan
from student_planner.checker import verify
from student_planner.loader import DEFAULT_COLLEGE, default_run

PROJECT = Path(__file__).resolve().parents[1]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def published_run():
    if configured := os.environ.get("MASAR_STUDENT_RUN"):
        return Path(configured)
    try:
        return default_run()
    except ValueError:
        return DEFAULT_COLLEGE / "extra information/masar_v2_output/result.json"


class InputAndOutput(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.college = self.work / "college"
        self.settings = self.college / "settings"
        (self.settings / "teachers").mkdir(parents=True)
        (self.college / "course_requirements").mkdir()
        write(self.college / "course_requirements/five_majors_degree_plans.json", {
            "records": [dict(course_code="001", course_name="مختبر", credit_hours=1)]})
        (self.settings / "rooms.csv").write_text(
            "room_id,room_name,building\nr1,مختبر الحاسوب,West\n", encoding="utf-8-sig")
        (self.settings / "teachers/teachers.csv").write_text(
            "teacher_id,teacher_name\nt1,مدرس تجريبي\n", encoding="utf-8-sig")
        write(self.settings / "operations.json", {"travel_minutes": {"West": {"East": 9}}})
        write(self.settings / "course_types.json", {"001": "lab"})
        self.public = self.work / "published"
        self.run = self.public / "runs" / "one"
        self.run.mkdir(parents=True)
        (self.public / "PUBLISHED_RUN.txt").write_text("one\n")
        self.event = dict(event_id="s1", room_id="r1", teacher_id="t1",
                          meetings=[dict(day=1, start=500, end=560)])
        self.section = dict(id="s1", name_ar="مختبر", status="scheduled", delivery="in_person",
                            course_code="001", students=12, section_number=1)
        self.result = dict(validation={"valid": True}, planned_sections=[self.section],
                           assignments=[self.event])
        write(self.run / "result.json", self.result)
        self.row = dict(courses=["001"], credit_limits={"min": 0, "max": 2},
                        preferences=[{"kind": "fewest_campus_days"}, {"kind": "short_gaps"}])

    def test_publication_resolution_and_join(self):
        for path in [self.public, self.run, self.run / "result.json"]:
            table = load_timetable(path, self.college)
            s, = table.sections["001"]
            self.assertEqual((s.building, s.planned_size, s.kind), ("West", 12, "lab"))
            self.assertEqual((s.teacher_name, s.room_name), ("مدرس تجريبي", "مختبر الحاسوب"))
            self.assertEqual(table.travel["West", "East"], 9)
        (self.public / "PUBLISHED_RUN.txt").write_text("../one")
        with self.assertRaises(ValueError):
            load_timetable(self.public, self.college)

    def test_external_building_and_online_contract(self):
        self.event["room_id"] = "ExternalRoom"
        self.section["teaching_location"] = "outside_it"
        for expected in ["outside_it", "Science", None]:
            if expected == "Science":
                write(self.settings / "operations.json", {
                    "travel_minutes": {}, "course_rules": {"001": {"building": expected}}})
            if expected is None:
                self.section["delivery"] = "online"
                self.event["room_id"] = None
            write(self.run / "result.json", self.result)
            s, = load_timetable(self.run, self.college).sections["001"]
            self.assertEqual(s.building, expected)
            self.assertEqual(len(s.meetings), 1)

    def test_refuse_invalid_validation_missing_assignments_or_malformed_meetings(self):
        for valid in [False, "true", 1]:
            write(self.run / "result.json", dict(self.result, validation={"valid": valid}))
            with self.assertRaises(ValueError):
                load_timetable(self.run, self.college)
        write(self.run / "result.json", dict(self.result, assignments=[]))
        with self.assertRaises(ValueError):
            load_timetable(self.run, self.college)
        self.event["meetings"][0]["end"] = 490
        write(self.run / "result.json", self.result)
        with self.assertRaises(ValueError):
            load_timetable(self.run, self.college)

    def test_invalid_requests(self):
        for changes in [dict(courses=[1]), dict(courses=["001", "001"]),
                        dict(demanding=["002"]), dict(preferences=[]),
                        dict(preferences=[{"kind": "short_gaps"}] * 2),
                        dict(credit_limits={"min": False, "max": 2})]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse_request(dict(self.row, **changes))

    def test_cli_outputs_and_permissions(self):
        args = [sys.executable, "-m", "student_planner", "--run", str(self.public),
                "--college", str(self.college), "--request", "request.json"]
        env = dict(os.environ, PYTHONPATH=str(PROJECT))
        for row, status, code in [(self.row, "ok", 0), ({}, "invalid", 2)]:
            write(self.work / "request.json", row)
            proc = subprocess.run(args, cwd=self.work, env=env, text=True, capture_output=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            output = self.work / "options.json"
            self.assertEqual(json.loads(output.read_text())["status"], status)
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            if code == 0:
                self.assertIn("الخيار", proc.stdout)
        self.result["planned_sections"] = []
        write(self.run / "result.json", self.result)
        write(self.work / "request.json", self.row)
        proc = subprocess.run(args, cwd=self.work, env=env, text=True, capture_output=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("مختبر", proc.stdout)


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
