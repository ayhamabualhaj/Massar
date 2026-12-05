"""Sunday-first college inputs, historical imports and exported assignments."""
import copy
import json
import unittest
from pathlib import Path

from massar.reports.timetable import table_rows
from massar.scheduling.checker import check_saved_timetable
from massar.scheduling.solver import solve
from massar.weekdays import DAY_NAMES, DAY_NUMBERS, OLD_WEEKDAYS, WEEKDAYS
from massar.weekdays import sunday_input, sunday_result
from test_planning import fixture

ROOT = Path(__file__).resolve().parents[1]


class WeekdayContractTests(unittest.TestCase):
    def test_active_templates_and_arabic_labels(self):
        for name in ("massar_section_templates", "massar_data_v2"):
            data = json.loads((ROOT / "data" / f"{name}.json").read_text())
            self.assertEqual(data["units"]["weekdays"], WEEKDAYS)
            self.assertEqual(data["patterns"]["UTT60"]["days"], [1, 3, 5])
            self.assertEqual(data["patterns"]["MW90"]["days"], [2, 4])
        for i, name in enumerate(("أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت"), 1):
            self.assertEqual(DAY_NAMES[i], name)
            self.assertEqual(DAY_NUMBERS[name], i)

    def test_legacy_patterns_blackouts_and_locks_convert_together(self):
        old = fixture((10,))
        old["units"] = {"weekdays": OLD_WEEKDAYS}
        pid = "ESTIMATED_SINGLE60_D7"
        old["patterns"] = {pid: dict(days=[7], duration=60, starts=[510, 570])}
        old["sections"][0]["pattern_id"] = pid
        old["section_pattern_options"] = {"C_1": [pid]}
        old["estimated_meeting_patterns"] = [{"pattern_ids": [pid]}]
        old["rooms"][0]["blackouts"] = [dict(day=7, start=510, end=570)]
        old["teachers"] = [dict(id="T", blackouts=[dict(day=6, start=600, end=660)])]
        old["commitments"] = [dict(section_id="C_1", course_code="C", days=[7],
                                   duration=60, start=570)]
        before = copy.deepcopy(old)
        data = sunday_input(old)
        new_pid = "ESTIMATED_SINGLE60_D1"
        self.assertEqual(data["patterns"][new_pid]["days"], [1])
        self.assertEqual(data["sections"][0]["pattern_id"], new_pid)
        self.assertEqual(data["section_pattern_options"]["C_1"], [new_pid])
        self.assertEqual(data["estimated_meeting_patterns"][0]["pattern_ids"], [new_pid])
        self.assertEqual(data["commitments"][0]["days"], [1])
        self.assertEqual(data["rooms"][0]["blackouts"][0]["day"], 1)
        self.assertEqual(data["teachers"][0]["blackouts"][0]["day"], 7)
        self.assertEqual(sunday_input(data), data)
        self.assertEqual(old, before)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            sunday_input(dict(old, day_numbering="sunday_first"))

    def test_legacy_solve_export_and_archived_replay(self):
        old = fixture((10,))
        old["units"] = {"weekdays": OLD_WEEKDAYS}
        old["patterns"]["P"]["days"] = [7, 2, 4]
        result = solve(old, plan_sections=False, seconds=2)
        self.assertEqual(result["day_numbering"], "sunday_first")
        self.assertEqual([m["day"] for m in result["assignments"][0]["meetings"]], [1, 3, 5])
        self.assertTrue(check_saved_timetable(old, result)["valid"])
        self.assertEqual(table_rows(old, result)[0]["الأيام"], "أحد،ثلاثاء،خميس")

        archived = copy.deepcopy(result)
        archived.pop("day_numbering")
        for m, day in zip(archived["assignments"][0]["meetings"], [7, 2, 4]):
            m["day"] = day
        self.assertTrue(check_saved_timetable(old, archived)["valid"])
        self.assertEqual(sunday_result(archived)["assignments"], result["assignments"])
        self.assertEqual(table_rows(old, archived)[0]["الأيام"], "أحد،ثلاثاء،خميس")
