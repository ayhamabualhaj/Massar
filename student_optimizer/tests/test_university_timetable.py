"""The university timetable: college rows, outside-college rows and nameless university rows."""
import csv
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from test_io import REFERENCE_TIMETABLE

from massar_data import load_input
from massar_data.adapters.loader import InputError
from massar_data.testing import SETTINGS, using_input, write_input
from student_optimizer import parse_request, plan
from student_optimizer.adapters.table import write_table
from student_optimizer.adapters.university import (
    NONE,
    UNIVERSITY_ROWS,
    _outside_rows,
    is_current,
    load_university_timetable,
    university_timetable,
    write_university_timetable,
)


class UniversityTimetable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.path = write_university_timetable(Path(cls.work.name) / "university.csv",
                                              college_timetable=REFERENCE_TIMETABLE)
        cls.table = load_university_timetable(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def test_rows_cover_inside_outside_and_university(self):
        with self.path.open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        with REFERENCE_TIMETABLE.open(encoding="utf-8-sig") as stream:
            college = list(csv.DictReader(stream))
        # The college's own rows come first, in the published order.
        self.assertEqual([r["رقم المادة"] for r in rows[:len(college)]],
                         [r["رقم المادة"] for r in college])
        codes = {r["رقم المادة"] for r in rows}
        self.assertTrue({"0302106", "0303106", "0202100", "0511231"} <= codes)
        university = [r for r in rows if r["رقم المادة"] == NONE]
        self.assertEqual([r["اسم المادة"] for r in university], list(UNIVERSITY_ROWS))
        self.assertTrue(all(r["من"] == NONE and r["الأيام"] == NONE for r in university))

    def test_related_courses_have_sections_in_their_building(self):
        calculus = self.table.sections["0302106"]
        self.assertGreaterEqual(len(calculus), 2)
        self.assertEqual(calculus[0].building, "كلية العلوم")
        self.assertEqual(self.table.course_types["0302106"], "related")
        self.assertEqual(self.table.sections["0612112"][0].building, "it_college")
        self.assertIn("0612490", self.table.activities)

    def test_first_year_keeps_six_college_hours_and_can_add_calculus(self):
        base = dict(program_id="CS", previously_enrolled=[], **SETTINGS)
        result = plan(self.table, parse_request(base))
        self.assertEqual(result["total_credits"], 6)
        self.assertEqual(result["credit_rule"]["university_hours"], 6)
        self.assertIn("0302106", result["enrollment"]["offered_eligible_courses"])
        pinned = plan(self.table, parse_request(dict(base, requested_courses=["0302106"])))
        types = pinned["enrollment"]["course_types"]
        chosen = [s["code"] for s in pinned["options"][0]["sections"]]
        self.assertIn("0302106", chosen)
        college = sum(self.table.credits[c] for c in chosen if types[c] == "college")
        self.assertEqual(college, 6)
        self.assertEqual(pinned["credit_rule"]["university_hours"], 3)

    def test_schedule_mentions_university_hours_without_names(self):
        result = plan(self.table, parse_request(dict(program_id="CS", previously_enrolled=[], **SETTINGS)))
        with tempfile.TemporaryFile("w+", encoding="utf-8", newline="") as stream:
            write_table(stream, result)
            stream.seek(0)
            *rows, first, second, total = csv.DictReader(stream)
        # 6 university hours are two 3-hour courses, one row each.
        for university in (first, second):
            self.assertEqual((university["رقم المادة"], university["الايام"]), (NONE, NONE))
            self.assertEqual(university["المادة"], "متطلب جامعة (3 ساعات)")
        self.assertIn("مجموع ساعات الفصل: 12", total["المادة"])
        # Each two-day section is one row with both days, as in the university schedule.
        self.assertEqual(len({(r["رقم المادة"], r["الشعبة"]) for r in rows}), len(rows))
        self.assertTrue(all(r["الايام"] == "إثنين،أربعاء" for r in rows))
        self.assertTrue(all(r["نوع المتطلب"] for r in rows))


if __name__ == "__main__":
    unittest.main()


class BuiltOnceForEveryStudent(unittest.TestCase):
    """The shared file is built once and only rebuilt when a source is newer than it."""

    def setUp(self):
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work)
        self.college = self.work / "timetable.csv"
        shutil.copy(REFERENCE_TIMETABLE, self.college)
        self.path = self.work / "university_timetable.csv"

    def _age(self, path, seconds):
        stamp = path.stat().st_mtime - seconds
        os.utime(path, (stamp, stamp))

    def test_built_when_missing_then_reused(self):
        self.assertFalse(is_current(self.path, self.college))
        university_timetable(self.path, self.college)
        self.assertTrue(is_current(self.path, self.college))
        # Up to date: a later call does not write it again.
        self.path.write_text("kept", encoding="utf-8")
        university_timetable(self.path, self.college)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "kept")

    def test_rebuilt_when_the_college_publishes_again(self):
        university_timetable(self.path, self.college)
        self._age(self.path, 60)  # The college timetable is now newer than the built file.
        self.path.write_text("old", encoding="utf-8")
        self._age(self.path, 60)
        self.assertFalse(is_current(self.path, self.college))
        table = load_university_timetable(university_timetable(self.path, self.college))
        self.assertTrue(table.sections)
        self.assertTrue(is_current(self.path, self.college))


class OutsideSectionsFromInput(unittest.TestCase):
    """The outside-college sections come from massar_data/input/outside_sections.json."""

    COURSES = [dict(code="0302106", name="تفاضل وتكامل", credit_hours=3, outside_department="science"),
               dict(code="0612102", name="برمجة", credit_hours=3, scheduled_by_college=True)]
    SECTION = dict(course_code="0302106", section_number=2, days=[2, 4], start="08:30", end="10:00",
                   room="قاعة العلوم", teaching_location="كلية العلوم")

    def test_section_becomes_a_timetable_row(self):
        with tempfile.TemporaryDirectory() as folder, \
                using_input(write_input(folder, courses=self.COURSES, outside_sections=[self.SECTION])):
            row, = _outside_rows()
        self.assertEqual((row["رقم المادة"], row["اسم المادة"], row["الشعبة"]), ("0302106", "تفاضل وتكامل", "2"))
        self.assertEqual((row["الأيام"], row["من"], row["إلى"]), ("إثنين،أربعاء", "08:30", "10:00"))
        self.assertEqual((row["المدرس"], row["الحد الأقصى للطلبة"]), ("غير محدد", ""))

    def test_section_of_a_college_course_is_rejected(self):
        wrong = dict(self.SECTION, course_code="0612102")
        with tempfile.TemporaryDirectory() as folder, \
                using_input(write_input(folder, courses=self.COURSES, outside_sections=[wrong])), \
                self.assertRaisesRegex(InputError, "no outside_department"):
            load_input()

    def test_end_before_start_is_rejected(self):
        wrong = dict(self.SECTION, end="08:00")
        with tempfile.TemporaryDirectory() as folder, \
                using_input(write_input(folder, courses=self.COURSES, outside_sections=[wrong])), \
                self.assertRaisesRegex(InputError, "end must be after start"):
            load_input()
