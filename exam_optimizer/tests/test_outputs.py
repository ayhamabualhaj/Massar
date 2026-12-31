"""exam_schedule.json has the rows of the CSV, without course names and with day numbers."""

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from exam_optimizer.adapters import outputs
from exam_optimizer.models.exams import Exam, Placement, RoomShare, Slot


class ScheduleJson(unittest.TestCase):
    def test_json_beside_the_csv(self):
        placements = [
            Placement(
                Exam('0612223', 'labs', 40, computer=True),
                Slot(0, date(2027, 1, 10), 540, 630),
                (RoomShare('LAB1', 'lab 1', 30), RoomShare('LAB2', 'lab 2', 10)),
            ),
            Placement(
                Exam('0613101', 'basics', 5), Slot(1, date(2027, 1, 16), 630, 720), (RoomShare('T1', 'r', 5),)
            ),
        ]
        with tempfile.TemporaryDirectory() as directory:
            table = outputs.write_schedule('final', placements, Path(directory))
            exported = outputs.write_schedule_json('final', placements, Path(directory))
            self.assertEqual(exported, table.with_suffix('.json'))
            saved = json.loads(exported.read_text(encoding='utf-8'))
            with table.open(encoding='utf-8-sig', newline='') as stream:
                rows = list(csv.DictReader(stream))
        self.assertEqual([row['اليوم'] for row in saved], [0, 6])  # Sunday and Saturday.
        for row in rows:
            del row['اسم المادة'], row['اليوم']
        same = [{key: str(value) for key, value in row.items() if key != 'اليوم'} for row in saved]
        self.assertEqual(same, rows)


if __name__ == '__main__':
    unittest.main()
