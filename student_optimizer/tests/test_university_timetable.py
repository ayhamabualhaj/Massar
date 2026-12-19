"""The university timetable: college rows, outside-college rows and nameless university rows."""
import csv
import tempfile
import unittest
from pathlib import Path

from student_optimizer import parse_request, plan
from student_optimizer.adapters.table import write_table
from student_optimizer.adapters.university import (
    COLLEGE_TIMETABLE,
    NONE,
    UNIVERSITY_ROWS,
    load_university_timetable,
    write_university_timetable,
)


class UniversityTimetable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.TemporaryDirectory()
        cls.path = write_university_timetable(Path(cls.work.name) / "university.csv")
        cls.table = load_university_timetable(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.work.cleanup()

    def test_rows_cover_inside_outside_and_university(self):
        with self.path.open(encoding="utf-8-sig") as stream:
            rows = list(csv.DictReader(stream))
        with COLLEGE_TIMETABLE.open(encoding="utf-8-sig") as stream:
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
        base = dict(program_id="CS", previously_enrolled=[])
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
        result = plan(self.table, parse_request(dict(program_id="CS", previously_enrolled=[])))
        with tempfile.TemporaryFile("w+", encoding="utf-8", newline="") as stream:
            write_table(stream, result)
            stream.seek(0)
            *rows, first, second, total = csv.DictReader(stream)
        # 6 university hours are two 3-hour courses, one row each.
        for university in (first, second):
            self.assertEqual((university["رقم المادة"], university["الايام"]), ("-", "-"))
            self.assertEqual(university["المادة"], "متطلب جامعة (3 ساعات)")
        self.assertIn("مجموع ساعات الفصل: 12", total["المادة"])
        # Each two-day section is one row with both days, as in the university schedule.
        self.assertEqual(len({(r["رقم المادة"], r["الشعبة"]) for r in rows}), len(rows))
        self.assertTrue(all(r["الايام"] == "إثنين،أربعاء" for r in rows))
        self.assertTrue(all(r["نوع المتطلب"] for r in rows))


if __name__ == "__main__":
    unittest.main()
