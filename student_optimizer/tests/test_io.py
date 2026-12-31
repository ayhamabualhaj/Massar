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
from massar_data.adapters.loader import check_student_file
from massar_data.core import views
from massar_data.testing import SETTINGS, using_input, write_input
from massar_data.testing import student as student_record
from student_optimizer import load_university_timetable, parse_request, plan
from student_optimizer.adapters.catalog import teacher_and_room_ids
from student_optimizer.adapters.students import read_students
from student_optimizer.adapters.table import schedule_json
from student_optimizer.adapters.university import (
    COLUMNS,
    DAY_NAMES,
    IT_LOCATION,
    NONE,
    students_changed_since,
    write_university_timetable,
)
from student_optimizer.core.checker import verify
from student_optimizer.core.request import NEUTRAL_SETTINGS, neutral_request
from scripts.student.run_student import main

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
            "الأيام": DAY_NAMES[1], "القاعة": "مختبر الحاسوب", "مكان التدريس": IT_LOCATION,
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
        # A new student of write_input's plan CS, which holds every course.
        self.row = {"program_id": "CS", "previously_enrolled": [], **SETTINGS, "requested_courses": ["0000001"],
                    "credit_limits": {"min": 0, "max": 2}}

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
        self.assertEqual([(m.day, m.start, m.end) for m in s.meetings], [(1, 500, 560)])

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
        request = parse_request(dict(self.row, preferred_days=[1, 2, 3, 4, 5, 6]))
        # One section meeting every weekday, each at its own time.
        self.save([college_row(من=clock(480 + d * 60), إلى=clock(540 + d * 60), الأيام=DAY_NAMES[d])
                   for d in range(7)])
        result = plan(self.load(), request)
        schedule, = result["options"]
        week = schedule["week"]
        self.assertEqual(schedule["campus_days"], list(range(7)))
        self.assertEqual([(m["day"], m["start"]) for m in week],
                         [(d, 480 + d * 60) for d in range(7)])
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
                        dict(time_window="08:00"),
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
        self.rows += [college_row(الشعبة="2", القاعة="Online", الأيام=DAY_NAMES[0],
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
                             ["confirmed_courses.csv", "course_requests.json",
                              "student_schedule.csv", "student_schedule.json"])
            exported = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
            with path.open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.DictReader(stream))
            if expected:
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0]["التفاصيل"])
                self.assertEqual(exported, rows)  # The reason, not an old schedule.
                continue
            self.assertNotIn("الخيار", rows[0])
            self.assertIn("2", rows.pop()["المادة"])  # Closing total row.
            self.assertEqual([r["رقم المادة"] for r in rows], ["0000001", "0000002"])
            self.assertEqual((rows[0]["الايام"], rows[0]["القاعة"]), ("أحد", "Online"))
            self.assertEqual((rows[0]["من"], rows[0]["الى"]), ("10:00", "11:00"))
            self.assertEqual((rows[1]["الايام"], rows[1]["من"]), (NONE, NONE))
            self.assertEqual([list(r) for r in exported],
                             [["رقم المادة", "الشعبة", "المدرس", "من", "الى", "الايام", "القاعة"]] * 2)
            self.assertEqual((exported[0]["الايام"], exported[0]["القاعة"]), ([0], "Online"))
            self.assertEqual((exported[1]["الايام"], exported[1]["من"], exported[1]["القاعة"]), ([], None, None))

    def test_a_shared_teacher_name_has_no_id(self):
        others = [dict(TEACHER, teacher_id=i, name=n) for i, n in [("t2", "مشترك"), ("t3", "مشترك")]]
        write_input(self.input, courses=[LAB], rooms=[ROOM], teachers=[TEACHER, *others])
        self.assertEqual(teacher_and_room_ids(), ({"مدرس تجريبي": "t1"}, {"مختبر الحاسوب": "r1"}))

    def test_schedule_json_uses_ids(self):
        section = dict(code="0000001", name="مختبر", number=2, delivery="in_person", category="تخصص إجباري",
                       teacher_name="مدرس تجريبي", room_name="مختبر الحاسوب",
                       meetings=[dict(day=day, start=600, end=660) for day in (0, 6)])
        outside = dict(section, code="0000002", teacher_name="غير محدد", room_name="قاعة العلوم")
        result = dict(status="ok", options=[dict(sections=[section, outside])])
        first, second = schedule_json(result, {"مدرس تجريبي": "t1"}, {"مختبر الحاسوب": "r1"})
        self.assertEqual(first, {"رقم المادة": "0000001", "الشعبة": 2, "المدرس": "t1", "من": "10:00",
                                 "الى": "11:00", "الايام": [0, 6], "القاعة": "r1"})
        # Outside the college there are no IDs: the text stays.
        self.assertEqual((second["المدرس"], second["القاعة"]), ("غير محدد", "قاعة العلوم"))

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

    def test_eligibility_with_and_without_a_feasible_schedule(self):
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
        profile = {"program_id": "CS", "previously_enrolled": [], **SETTINGS, "credit_limits": {"min": 1, "max": 1}}
        output = self.work / "result.json"
        args += ["--output", str(output)]
        for row, status in [(profile, 0), (dict(profile, requested_courses=["0000001"]), 1)]:
            write(source, row)
            self.assertEqual(self.run_main(args)[0], status)
            result = json.loads(output.read_text(encoding="utf-8"))
            enrollment = result["enrollment"]
            self.assertEqual(enrollment["offered_eligible_courses"], ["0000001", "0000002"])
            self.assertEqual(enrollment["concurrent_requirements"], {"0000001": ["0000002"]})
            # Eligible, but the timetable has no section of it this term.
            self.assertEqual(enrollment["not_offered_courses"], ["0000003"])
            chosen = [s["code"] for option in result["options"] for s in option["sections"]]
            self.assertEqual(chosen, ["0000002"] if status == 0 else [])

    def test_each_student_brings_their_own_settings(self):
        own = {**SETTINGS, "difficulty": "hard", "credit_limits": {"min": 0, "max": 3}, "requested_courses": ["0000001"],
               "preferred_days": [0], "time_window": {"start": "08:00"}}
        students = [student_record("S1", **own), student_record("S2")]
        write_input(self.input, courses=[LAB], students=students, rooms=[ROOM], teachers=[TEACHER])
        # The records stay without the settings, so the college's demand and the timetable
        # check never see them.
        self.assertEqual(views.student_settings(load_input()), {"S1": own, "S2": SETTINGS})
        self.assertEqual(dict(read_students())["S1"], {"program_id": "CS", "previously_enrolled": []})
        output = self.work / "result.json"
        for extra, level in [([], "hard"), (["--difficulty", "easy"], "easy")]:
            self.assertEqual(self.run_main(["--student", "S1", "--output", str(output), *extra])[0], 0)
            result = json.loads(output.read_text())
            self.assertEqual(result["difficulty"], level)
            item, = result["options"]
            prefs = item["preferences"]
            self.assertEqual([p["kind"] for p in prefs[:2]], ["preferred_days", "time_window"])
            self.assertFalse(prefs[0]["met"])  # The lab meets on Monday.
            self.assertTrue(prefs[1]["met"])

    def test_a_student_file_carries_settings_the_same_way(self):
        source, output = self.work / "request.json", self.work / "result.json"
        write(source, {"program_id": "CS", "previously_enrolled": [],
                       "settings": {**SETTINGS, "difficulty": "hard", "credit_limits": {"min": 0, "max": 3}}})
        self.assertEqual(self.run_main(["--request", str(source), "--output", str(output)])[0], 0)
        self.assertEqual(json.loads(output.read_text())["difficulty"], "hard")

    def test_wrong_settings_are_refused_before_planning(self):
        output = self.work / "result.json"
        wrong = [student_record(difficulty="unknown")]
        write_input(self.input, courses=[LAB], students=wrong, rooms=[ROOM], teachers=[TEACHER])
        with patch("scripts.student.run_student.plan") as solver:
            self.assertEqual(self.run_main(["--student", "S1", "--output", str(output)])[0], 2)
            solver.assert_not_called()
        unknown = [student_record(requested_courses=["0000009"])]
        write_input(self.input, courses=[LAB], students=unknown, rooms=[ROOM], teachers=[TEACHER])
        with self.assertRaisesRegex(InputError, "settings name course 0000009"):
            load_input()

    def load_student(self, record):
        write_input(self.input, courses=[LAB], students=[record], rooms=[ROOM], teachers=[TEACHER])
        return load_input()

    def test_the_input_needs_every_setting(self):
        self.load_student(student_record())  # Nothing special chosen: valid.
        without = student_record()
        del without["settings"]
        for record in (without, dict(without, settings=None)):
            with self.subTest(record), self.assertRaisesRegex(InputError, r"students\.0\.settings: "):
                self.load_student(record)
        for name in SETTINGS:
            record = student_record()
            del record["settings"][name]
            with self.subTest(missing=name), \
                    self.assertRaisesRegex(InputError, rf"students\.0\.settings\.{name}: Field required"):
                self.load_student(record)

    def test_null_only_where_it_has_a_meaning(self):
        for name in ("time_window", "lunch_break", "target_credits", "credit_limits"):
            with self.subTest(allowed=name):
                data = self.load_student(student_record(**{name: None}))
                self.assertIsNone(views.student_settings(data)["S1"][name])
        for name in ("difficulty", "requested_courses", "demanding", "preferred_days"):
            with self.subTest(refused=name), \
                    self.assertRaisesRegex(InputError, rf"students\.0\.settings\.{name}: "):
                self.load_student(student_record(**{name: None}))
        wishes = dict(preferred_days=[1, 3], time_window={"end": "14:00"},
                      lunch_break={"start": "12:00", "end": "14:00", "minutes": 45})
        data = self.load_student(student_record(**wishes))
        self.assertEqual({k: views.student_settings(data)["S1"][k] for k in wishes}, wishes)
        for name, field in (("time_window", "start"), ("time_window", "end"), ("lunch_break", "minutes")):
            wish = {"start": "12:00", "end": "14:00", field: None}
            with self.subTest(wish=name, field=field), \
                    self.assertRaisesRegex(InputError, rf"settings\.{name}\.{field}"):
                self.load_student(student_record(**{name: wish}))
        for removed in (dict(preferences=[]), dict(outside_hours=None)):
            with self.subTest(removed), self.assertRaises(InputError):
                self.load_student(student_record(**removed))

    def test_the_planner_never_fills_in_a_setting(self):
        for name in SETTINGS:
            row = {k: v for k, v in self.row.items() if k != name}
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, f"ناقصة: {name}"):
                parse_request(row)
            # The one-run pace does not stand in for a missing setting either.
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, f"ناقصة: {name}"):
                parse_request(row, difficulty="easy")
        for name in ("difficulty", "requested_courses", "demanding", "preferred_days"):
            with self.subTest(null=name), self.assertRaisesRegex(ValueError, f"null: {name}"):
                parse_request(dict(self.row, **{name: None}))
        for name in ("time_window", "lunch_break", "target_credits", "credit_limits"):
            with self.subTest(allowed=name):
                parse_request(dict(self.row, **{name: None}))
        with self.assertRaises(ValueError):
            parse_request(dict(self.row, time_window={"start": None}))

    def test_a_request_file_needs_every_setting(self):
        source, output = self.work / "request.json", self.work / "result.json"
        record = {"program_id": "CS", "previously_enrolled": []}
        partial = {k: v for k, v in SETTINGS.items() if k != "demanding"}
        for row, named in ((record, "difficulty"), (dict(record, settings=partial), "demanding")):
            with self.subTest(named), patch("scripts.student.run_student.plan") as solver:
                write(source, row)
                self.assertEqual(self.run_main(["--request", str(source), "--output", str(output)])[0], 2)
                solver.assert_not_called()
                self.assertIn(named, json.loads(output.read_text())["message"])

    def test_the_college_ignores_personal_settings(self):
        record = {"program_id": "CS", "previously_enrolled": []}
        self.assertEqual(NEUTRAL_SETTINGS, SETTINGS)
        own = dict(record, **{**SETTINGS, "difficulty": "hard", "requested_courses": ["0000001"], "target_credits": 3})
        self.assertEqual(neutral_request(own), neutral_request(record))
        self.assertEqual(neutral_request(own, ["0000002"]).courses, ("0000002",))

    def test_plans_the_student_file_of_the_input_folder(self):
        args = ["--output", str(self.work / "result.json")]
        with patch("scripts.student.run_student.plan", side_effect=ValueError("stop")) as solver:
            self.assertEqual(self.run_main(args)[0], 2)  # No student.json: nothing is planned.
            solver.assert_not_called()
            write(self.input / "student.json", {"program_id": "CS", "previously_enrolled": [],
                                                "settings": {**SETTINGS, "difficulty": "hard"}})
            self.run_main(args)
            request = solver.call_args.args[1]
            self.assertEqual((request.program_id, request.difficulty), ("CS", "hard"))
            solver.reset_mock()
            (self.input / "student.json").write_text("{", encoding="utf-8")
            self.assertEqual(self.run_main(args)[0], 2)
            solver.assert_not_called()

    def test_unknown_course_codes_are_refused(self):
        """A mistyped code stops the check and the planner, and both name it."""
        good = {"program_id": "CS", "previously_enrolled": [], "settings": dict(SETTINGS)}
        path, output = self.input / "student.json", self.work / "result.json"
        write(path, good)
        self.assertEqual(check_student_file(self.input).program_id, "CS")
        for code, wrong in (
                (2, dict(good, previously_enrolled=[{"course_code": "0612119", "status": "passed"}])),
                (1, dict(good, settings=dict(SETTINGS, requested_courses=["0612119"]))),
                (2, dict(good, settings=dict(SETTINGS, demanding=["0612119"])))):
            with self.subTest(wrong):
                write(path, wrong)
                with self.assertRaisesRegex(InputError, "0612119"):
                    check_student_file(self.input)
                self.assertEqual(self.run_main(["--output", str(output)])[0], code)
                self.assertIn("0612119", output.read_text(encoding="utf-8"))
        path.unlink()
        self.assertIsNone(check_student_file(self.input))  # The file may be missing.


class PublishedTimetable(unittest.TestCase):
    def test_real_published_schedule_end_to_end(self):
        table = reference_table()
        multiples = [c for c, ss in table.sections.items() if len(ss) > 1]
        self.assertTrue(multiples)
        self.assertTrue(any(s.kind == "lab" for ss in table.sections.values() for s in ss))
        self.assertTrue(any(s.delivery == "online" for ss in table.sections.values() for s in ss))
        # Use actual candidates; the particular offered codes may change next term.
        for courses in combinations(multiples, 2):
            # A study plan holding just these two courses, so the planner picks only them.
            planned = with_program(table, courses)
            req = parse_request(student(courses, credit_limits={"min": 0, "max": 18}))
            result = plan(planned, req)
            if result["options"]:
                break
        self.assertTrue(result["options"])
        for opt in result["options"]:
            ids = {row["id"] for row in opt["sections"]}
            sections = [s for c in courses for s in table.sections[c] if s.id in ids]
            verify(planned, req, sections)
            self.assertEqual(len(sections), len(courses))
