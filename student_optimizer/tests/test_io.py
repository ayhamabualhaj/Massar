"""Exercise the timetable CSV, private CLI output, and the reference run's real timetable."""
import csv
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from test_planner import student, with_program

from massar_data import InputError, load_input
from massar_data.core import views
from massar_data.testing import using_input, write_input
from student_optimizer import load_university_timetable, parse_request, plan
from student_optimizer.adapters.students import read_students
from student_optimizer.adapters.university import (
    COLUMNS,
    DAY_NAMES,
    IT_LOCATION,
    NONE,
    students_changed_since,
    write_university_timetable,
)
from student_optimizer.core.checker import verify
from scripts.student.run_student import DEFAULT_SETTINGS, _default_settings, main

PROJECT = Path(__file__).resolve().parents[1]
# The reference run's college timetable: tests read it, not the live publication, so a new
# college run does not change them.
REFERENCE_TIMETABLE = PROJECT.parent / "college_optimizer/extra information/college_output/timetable.csv"
LAB = dict(code="0000001", name="مختبر", credit_hours=1, kind="lab", scheduled_by_college=True, offered=True)
ROOM = dict(room_id="r1", name="مختبر الحاسوب", type="computer_lab", capacity=30)
TEACHER = dict(teacher_id="t1", name="مدرس تجريبي", active=True, rank="مدرس")


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def reference_table():
    """The planner's timetable built from the reference run with the real outside sections."""
    with tempfile.TemporaryDirectory() as folder:
        built = write_university_timetable(Path(folder) / "university.csv",
                                           college_timetable=REFERENCE_TIMETABLE)
        return load_university_timetable(built)


def clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def college_row(**fields):
    """One row of a college timetable.csv: the lab, section 1, Monday 08:20-09:20 by default."""
    return {"رقم المادة": "0000001", "اسم المادة": "مختبر", "المدرس": "مدرس تجريبي", "الشعبة": "1",
            "عدد الطلبة": "12", "الحد الأقصى للطلبة": "30", "من": "08:20", "إلى": "09:20",
            "الأيام": DAY_NAMES[2], "القاعة": "مختبر الحاسوب", "مكان التدريس": IT_LOCATION,
            "ملاحظات": "", "الفئة": "all", **fields}


def write_college(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


class InputAndOutput(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.input = self.work / "input"
        self.write_input([LAB])
        self.enterContext(using_input(self.input))
        self.college_csv = self.work / "timetable.csv"
        self.university = self.work / "university_timetable.csv"
        self.rows = [college_row()]
        self.save()
        # The planner reads the university timetable built from this test's college timetable.
        self.enterContext(patch("scripts.student.run_student.university_timetable", self.build))
        # The defaults of this test, so editing settings.json does not change the tests.
        self.defaults = self.work / "settings.json"
        write(self.defaults, {})
        self.enterContext(patch("scripts.student.run_student.DEFAULT_SETTINGS", self.defaults))
        # A new student of write_input's plan CS, which holds every course.
        self.row = dict(program_id="CS", previously_enrolled=[], requested_courses=["0000001"],
                        credit_limits={"min": 0, "max": 2}, preferences=[{"kind": "fewest_campus_days"}, {"kind": "short_gaps"}])

    def save(self, rows=None):
        write_college(self.college_csv, self.rows if rows is None else rows)

    def build(self):
        return write_university_timetable(self.university, college_timetable=self.college_csv)

    def load(self):
        return load_university_timetable(self.build())

    def write_input(self, courses, programs=None):
        """The university data of this test: the courses, one room and one teacher."""
        write_input(self.input, courses=courses, programs=programs, rooms=[ROOM], teachers=[TEACHER])

    def test_row_becomes_a_section(self):
        s, = self.load().sections["0000001"]
        self.assertEqual((s.building, s.planned_size, s.kind), ("it_college", 12, "lab"))
        self.assertEqual((s.teacher_name, s.room_name), ("مدرس تجريبي", "مختبر الحاسوب"))
        self.assertEqual([(m.day, m.start, m.end) for m in s.meetings], [(2, 500, 560)])

    def test_external_building_and_online_contract(self):
        for fields, building, delivery in [
                (dict(القاعة="ExternalRoom", **{"مكان التدريس": "outside_it"}), "outside_it", "in_person"),
                (dict(القاعة="Online"), None, "online")]:
            self.save([college_row(**fields)])
            s, = self.load().sections["0000001"]
            self.assertEqual((s.building, s.delivery), (building, delivery))
            self.assertEqual(len(s.meetings), 1)

    def test_all_seven_weekdays_in_preferences_and_exports(self):
        from student_optimizer.adapters.table import write_table

        expected = ["أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت"]
        request = parse_request(dict(self.row, preferences=[{"kind": "days_off", "days": [1]}]))
        # One section meeting every weekday, each at its own time.
        self.save([college_row(من=clock(420 + d * 60), إلى=clock(480 + d * 60), الأيام=DAY_NAMES[d])
                   for d in range(1, 8)])
        result = plan(self.load(), request)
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

    def test_refuse_malformed_meetings_or_unknown_courses(self):
        for rows in [[college_row(إلى="08:00")],                                # ends before it starts
                     [college_row(من="8h")],                                    # not a time
                     [college_row(الأيام="يوم")],                               # not a weekday
                     [college_row(), college_row(من="09:00", إلى="10:00")],     # overlaps itself
                     [college_row(**{"رقم المادة": "0000009"})]]:               # in no study plan
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.save(rows)
                self.load()

    def test_invalid_requests(self):
        for changes in [dict(requested_courses=[1]),
                        dict(requested_courses=["0000001", "0000001"]),
                        dict(previously_enrolled=["0000001"]), dict(difficulty="advanced"),
                        dict(preferences={"kind": "short_gaps"}),
                        dict(preferences=[{"kind": "short_gaps"}] * 2),
                        dict(credit_limits={"min": False, "max": 2})]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                parse_request(dict(self.row, **changes))

    def run_main(self, args):
        """Run the command; returns (exit code, what it printed)."""
        printed = io.StringIO()
        with redirect_stdout(printed), redirect_stderr(io.StringIO()):
            code = main(args)
        return code, printed.getvalue()

    def test_cli_outputs_and_permissions(self):
        output = self.work / "options.json"
        args = ["--request", str(self.work / "request.json"), "--output", str(output)]
        for row, status, code in [(self.row, "ok", 0), ({}, "invalid", 2)]:
            write(self.work / "request.json", row)
            returned, printed = self.run_main(args)
            self.assertEqual(returned, code)
            self.assertEqual(json.loads(output.read_text())["status"], status)
            self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o644)
            if code == 0:
                self.assertIn("جدولك", printed)
        self.save([])  # The college published no section of the course.
        write(self.work / "request.json", self.row)
        returned, printed = self.run_main(args)
        self.assertEqual(returned, 1)
        self.assertIn("0000001", printed)

    def test_default_csv_table_and_failed_request(self):
        self.write_input([LAB, dict(code="0000002", name="مشروع", credit_hours=1, kind="graduation_project",
                                    scheduled_by_college=True, offered=True)])
        self.rows += [college_row(الشعبة="2", القاعة="Online", الأيام=DAY_NAMES[1],
                                  من="10:00", إلى="11:00"),
                      # The graduation project: a room-free activity with no time.
                      college_row(**{"رقم المادة": "0000002", "اسم المادة": "مشروع", "من": NONE,
                                     "إلى": NONE, "الأيام": NONE, "القاعة": "لا يتطلب قاعة"})]
        self.save()
        row = dict(self.row, requested_courses=["0000001", "0000002"])
        source = self.work / "request.json"
        args = ["--request", str(source)]
        path = self.work / "student_output/student_schedule.csv"
        path.parent.mkdir(parents=True)
        # The demand and the confirmed courses share this folder: a planner run must leave them alone.
        (path.parent / "course_requests.json").write_text("x")
        (path.parent / "confirmed_courses.csv").write_text("x")
        for request, expected in [(row, 0), ({}, 2), (row, 1)]:
            if expected == 1:
                self.save([])
            write(source, request)
            with patch("scripts.student.run_student.STUDENT_OUTPUT", path.parent), redirect_stdout(io.StringIO()):
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(main(args), expected)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            self.assertFalse((self.work / "output").exists())  # Nothing is written into the code folder.
            self.assertEqual(sorted(p.name for p in path.parent.iterdir()),
                             ["confirmed_courses.csv", "course_requests.json", "eligible_courses.csv",
                              "student_schedule.csv"])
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
            self.assertEqual((rows[1]["الايام"], rows[1]["من"]), (NONE, NONE))

    def test_warns_when_the_students_changed_after_the_timetable(self):
        built = self.college_csv.stat().st_mtime
        for source, changed, expected in [("students", 3600, "students.json"), ("students", -3600, None),
                                          ("students", 5, None),  # a new clone: written together
                                          ("forecast", 3600, None)]:  # not built from the students
            with self.subTest(source=source, changed=changed):
                write_input(self.input, courses=[LAB], rooms=[ROOM], teachers=[TEACHER],
                            rules=dict(current_year=2026, current_semester=1, demand_source=source))
                for file in self.input.iterdir():
                    os.utime(file, (built - 7200, built - 7200))
                os.utime(self.input / "students.json", (built + changed, built + changed))
                with using_input(self.input):
                    self.assertEqual(students_changed_since(self.college_csv), expected)

    def test_eligibility_csv_with_and_without_a_feasible_schedule(self):
        courses = [dict(code=c, name=n, credit_hours=1, scheduled_by_college=True, offered=True) for c, n in
                   [("0000001", "مختبر"), ("0000002", "محاضرة"), ("0000003", "مادة غير مطروحة")]]
        plan = [dict(code=c["code"], category="كلية إجباري") for c in courses]
        plan[0]["prerequisites"] = [dict(code="0000002", concurrent_allowed=True)]
        self.write_input(courses, [dict(program_id="CS", name="علم الحاسوب", plan_year=2026,
                                          major_elective_credits=9, university_elective_credits=9, courses=plan)])
        self.rows.append(college_row(**{"رقم المادة": "0000002", "اسم المادة": "محاضرة"}))
        self.save()
        source = self.work / "request.json"
        args = ["--request", str(source)]
        profile = dict(program_id="CS", previously_enrolled=[], credit_limits={"min": 1, "max": 1})
        path = self.work / "student_output/eligible_courses.csv"
        for row, status in [(profile, 0), (dict(profile, requested_courses=["0000001"]), 1), ({}, 2)]:
            write(source, row)
            with patch("scripts.student.run_student.STUDENT_OUTPUT", self.work / "student_output"), \
                    redirect_stdout(io.StringIO()):
                with redirect_stderr(io.StringIO()):
                    self.assertEqual(main(args), status)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if status == 2:
                self.assertEqual(list(rows[0]), ["الحالة"])
                continue
            self.assertEqual([r["رقم المادة"] for r in rows], ["0000001", "0000002", "0000003"])
            self.assertEqual(rows[0]["مواد يجب تسجيلها معها"], "محاضرة (0000002)")
            self.assertEqual(rows[0]["ضمن الجدول المقترح"], "لا")
            self.assertEqual(rows[1]["ضمن الجدول المقترح"], "نعم" if status == 0 else "لا")
            # Eligible, but the timetable has no section of it this term.
            self.assertEqual(rows[2]["ضمن الجدول المقترح"], "غير مطروحة هذا الفصل")

    def test_each_student_brings_their_own_settings(self):
        own = {"difficulty": "hard", "credit_limits": {"min": 0, "max": 3}, "requested_courses": ["0000001"],
               "preferences": [{"kind": "time_window", "start": "08:00"}, {"kind": "days_off", "days": [2]}]}
        students = [dict(student_id="S1", program_id="CS", settings=own), dict(student_id="S2", program_id="CS")]
        write_input(self.input, courses=[LAB], students=students, rooms=[ROOM], teachers=[TEACHER])
        # Only the student who chose something has settings; the records stay without them,
        # so the college's demand and the timetable check never see them.
        self.assertEqual(views.student_settings(load_input()), {"S1": own})
        self.assertEqual(dict(read_students())["S1"], {"program_id": "CS", "previously_enrolled": []})
        output = self.work / "result.json"
        for extra, level in [([], "hard"), (["--difficulty", "easy"], "easy")]:
            self.assertEqual(self.run_main(["--student", "S1", "--output", str(output), *extra])[0], 0)
            result = json.loads(output.read_text())
            self.assertEqual(result["difficulty"], level)
            item, = result["options"]
            prefs = item["preferences"]
            self.assertEqual([p["kind"] for p in prefs[:2]], ["time_window", "days_off"])
            self.assertTrue(prefs[0]["met"])
            self.assertFalse(prefs[1]["met"])  # The lab meets on Monday.

    def test_a_student_file_carries_settings_the_same_way(self):
        source, output = self.work / "request.json", self.work / "result.json"
        write(source, {"program_id": "CS", "previously_enrolled": [],
                       "settings": {"difficulty": "hard", "credit_limits": {"min": 0, "max": 3}}})
        self.assertEqual(self.run_main(["--request", str(source), "--output", str(output)])[0], 0)
        self.assertEqual(json.loads(output.read_text())["difficulty"], "hard")

    def test_wrong_settings_are_refused_before_planning(self):
        output = self.work / "result.json"
        wrong = [dict(student_id="S1", program_id="CS", settings={"difficulty": "unknown"})]
        write_input(self.input, courses=[LAB], students=wrong, rooms=[ROOM], teachers=[TEACHER])
        with patch("scripts.student.run_student.plan") as solver:
            self.assertEqual(self.run_main(["--student", "S1", "--output", str(output)])[0], 2)
            solver.assert_not_called()
        unknown = [dict(student_id="S1", program_id="CS", settings={"requested_courses": ["0000009"]})]
        write_input(self.input, courses=[LAB], students=unknown, rooms=[ROOM], teachers=[TEACHER])
        with self.assertRaisesRegex(InputError, "settings name course 0000009"):
            load_input()

    def test_the_students_choices_replace_the_default_settings(self):
        window, days_off = {"kind": "time_window", "end": "14:00"}, {"kind": "days_off", "days": [5]}
        students = [dict(student_id="S1", program_id="CS"),
                    dict(student_id="S2", program_id="CS",
                         settings={"difficulty": "hard", "outside_hours": None, "preferences": [window]}),
                    dict(student_id="S3", program_id="CS", settings={"preferences": []})]
        write_input(self.input, courses=[LAB], students=students, rooms=[ROOM], teachers=[TEACHER])
        write(self.defaults, {"difficulty": "easy", "outside_hours": 3, "target_credits": None,
                              "preferences": [days_off]})
        for student_id, level, wishes in (("S1", "easy", {"days_off"}), ("S2", "hard", {"time_window"}),
                                          ("S3", "easy", set())):
            with self.subTest(student_id), patch("scripts.student.run_student.plan",
                                                 side_effect=ValueError("stop")) as solver:
                self.run_main(["--student", student_id, "--output", str(self.work / "result.json")])
                request = solver.call_args.args[1]
                self.assertEqual((request.difficulty, request.outside_hours), (level, 3))
                self.assertEqual({p.kind for p in request.preferences} & {"days_off", "time_window"}, wishes)

    def test_default_settings_can_have_comment_lines(self):
        self.defaults.write_text('// a note\n{\n  // the pace\n  "difficulty": "easy"\n}\n', encoding="utf-8")
        self.assertEqual(_default_settings(self.defaults), {"difficulty": "easy"})
        self.assertIn("preferences", _default_settings(DEFAULT_SETTINGS))  # The real file can be read.

    def test_wrong_default_settings_stop_before_planning(self):
        write_input(self.input, courses=[LAB], students=[dict(student_id="S1", program_id="CS")],
                    rooms=[ROOM], teachers=[TEACHER])
        output = self.work / "result.json"
        with patch("scripts.student.run_student.plan") as solver:
            for wrong in ('{"difficulty": "unknown"}', '{"program_id": "AI"}', "[]", "{", None):
                with self.subTest(wrong):
                    if wrong is None:
                        self.defaults.unlink()
                    else:
                        self.defaults.write_text(wrong, encoding="utf-8")
                    self.assertEqual(self.run_main(["--student", "S1", "--output", str(output)])[0], 2)
            solver.assert_not_called()
        self.assertFalse(output.exists())

    def test_the_student_must_be_named(self):
        # Only the student who asks is planned: with no --student or --request, nothing is.
        with patch("scripts.student.run_student.plan") as solver:
            code, _ = self.run_main(["--output", str(self.work / "result.json")])
            solver.assert_not_called()
        self.assertEqual(code, 2)


class PublishedTimetable(unittest.TestCase):
    def test_real_published_schedule_end_to_end(self):
        table = reference_table()
        multiples = [c for c, ss in table.sections.items() if len(ss) > 1]
        self.assertTrue(multiples)
        self.assertTrue(any(s.kind == "lab" for ss in table.sections.values() for s in ss))
        self.assertTrue(any(s.delivery == "online" for ss in table.sections.values() for s in ss))
        # Use actual candidates; the particular offered codes may change next term.
        preferences = [{"kind": "lighter_days"}, {"kind": "short_gaps"}]
        for courses in combinations(multiples, 2):
            # A study plan holding just these two courses, so the planner picks only them.
            planned = with_program(table, courses)
            req = parse_request(student(courses, credit_limits={"min": 0, "max": 18},
                                        preferences=preferences))
            result = plan(planned, req)
            if result["options"]:
                break
        self.assertTrue(result["options"])
        for opt in result["options"]:
            ids = {row["id"] for row in opt["sections"]}
            sections = [s for c in courses for s in table.sections[c] if s.id in ids]
            verify(planned, req, sections)
            self.assertEqual(len(sections), len(courses))
