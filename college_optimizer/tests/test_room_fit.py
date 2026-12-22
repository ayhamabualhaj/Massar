import unittest

from test_planning import fixture

from college_optimizer.core.shared.fill import section_fill
from college_optimizer.core.shared.scheduling.checker import inspect_solution
from college_optimizer.core.shared.scheduling.room_fit import fit_rooms
from college_optimizer.core.shared.sections import close_small_courses
from college_optimizer.core.shared.validation import prepare


def rooms_fixture():
    """Course C (10 students) and course D (60 students) in a 70-seat room and a 20-seat room."""
    data = fixture((10,), capacity=70)
    data['rooms'].append(dict(data['rooms'][0], id='SMALL', capacity=20))
    data['sections'].append(dict(data['sections'][0], id='D_1', course_code='D', students=60))
    return data


def placed(data, rooms_and_starts):
    """A checked result with each section at the given (room, start)."""
    assignments = []
    for section in data['sections']:
        room, start = rooms_and_starts[section['id']]
        days = data['patterns'][section['pattern_id']]['days']
        assignments.append(
            dict(
                event_id=section['id'],
                source_ids=[section['id']],
                start=start,
                room_id=room,
                meetings=[dict(day=day, start=start, end=start + 60) for day in days],
            )
        )
    validation = inspect_solution(prepare(data), assignments)
    assert validation['valid'], validation['errors']
    return dict(has_solution=True, assignments=assignments, validation=validation, diagnostics=[])


class RoomFitTests(unittest.TestCase):
    def test_a_small_section_moves_to_a_free_smaller_room_and_keeps_its_time(self):
        data = rooms_fixture()
        result = placed(data, {'C_1': ('R', 510), 'D_1': ('R', 570)})
        fit_rooms(result, data)
        rooms = {a['event_id']: (a['room_id'], a['start']) for a in result['assignments']}
        self.assertEqual(rooms, {'C_1': ('SMALL', 510), 'D_1': ('R', 570)})
        self.assertEqual(result['room_fit']['seats_before'], 140)
        self.assertEqual(result['room_fit']['seats_after'], 90)
        self.assertTrue(inspect_solution(prepare(data), result['assignments'])['valid'])

    def test_a_busy_small_room_is_not_double_booked(self):
        data = rooms_fixture()
        data['sections'].append(dict(data['sections'][0], id='E_1', course_code='E', students=15))
        # E already holds SMALL at 510, so C keeps the large room at that time.
        result = placed(data, {'C_1': ('R', 510), 'D_1': ('R', 570), 'E_1': ('SMALL', 510)})
        before = [dict(a) for a in result['assignments']]
        fit_rooms(result, data)
        self.assertEqual(result['assignments'], before)
        self.assertEqual(result['room_fit']['sections_moved'], 0)


class CloseSmallCoursesTests(unittest.TestCase):
    def test_a_course_under_the_share_of_its_smallest_room_is_closed(self):
        data = rooms_fixture()  # Smallest room: 20 seats. C has 10 students (50%), D has 60.
        data['groups'] = [
            dict(id='G', students=10, section_ids=['C_1', 'D_1'], splittable=True, course_codes=['C', 'D']),
            dict(id='H', students=10, section_ids=['C_1'], splittable=True),
        ]
        self.assertIs(close_small_courses(data, 0), data)
        self.assertIs(close_small_courses(data, 0.5), data)  # Exactly 50% stays open.
        closed = close_small_courses(data, 0.6)
        self.assertEqual([s['id'] for s in closed['sections']], ['D_1'])
        self.assertEqual(closed['groups'], [dict(data['groups'][0], section_ids=['D_1'], course_codes=['D'])])
        self.assertEqual(
            closed['closed_courses'],
            [
                dict(
                    course_code='C',
                    room_requirement='lecture',
                    weekly_minutes=120,
                    students=10,
                    smallest_room=20,
                )
            ],
        )
        self.assertEqual(len(data['sections']), 2)  # The input is not changed.

    def test_online_courses_stay_open(self):
        data = fixture((3,))
        data['sections'][0].update(delivery='online', room_requirement='online')
        self.assertIs(close_small_courses(data, 0.9), data)


class SectionFillTests(unittest.TestCase):
    def test_fill_is_split_by_courses_with_one_or_several_sections(self):
        data = rooms_fixture()
        data['sections'].append(dict(data['sections'][1], id='D_2', section_number=2, students=50))
        result = placed(data, {'C_1': ('SMALL', 510), 'D_1': ('R', 570), 'D_2': ('R', 630)})
        report = section_fill(data, result)
        self.assertEqual(report['all'], dict(sections=3, students=120, seats=160, percent=75.0))
        self.assertEqual(report['several_sections'], dict(sections=2, students=110, seats=140, percent=78.6))
        self.assertEqual(report['one_section'], dict(sections=1, students=10, seats=20, percent=50.0))
        self.assertEqual(section_fill(data, dict(has_solution=False)), {})


if __name__ == '__main__':
    unittest.main()


class EvenSplitFillTests(unittest.TestCase):
    def test_a_course_too_big_for_one_room_may_split_evenly_under_the_fill(self):
        from college_optimizer.core.shared.sections import minimum_enrollment

        # 80 students, biggest room 78: two sections of 40, although 75% of 69 seats is 52.
        self.assertEqual(minimum_enrollment(69, 80, 0.75, largest=78), 40)
        self.assertEqual(minimum_enrollment(69, 80, 0.75), 52)  # Without the biggest room: as before.
        self.assertEqual(minimum_enrollment(38, 130, 0.75, largest=38), 29)  # The fill is lower: it stays.
        self.assertEqual(minimum_enrollment(70, 10, 0.75, largest=78), 10)  # One section holds all.


class CourseRoomTests(unittest.TestCase):
    def test_the_room_column_sets_where_each_course_may_meet(self):
        from college_optimizer.core.shared.sections import with_course_rooms

        data = rooms_fixture()
        changed = with_course_rooms(data, {'C': 'classroom', 'D': 'lab', 'X': 'lab'})
        requirements = {s['id']: s['room_requirement'] for s in changed['sections']}
        self.assertEqual(requirements, {'C_1': 'classroom_only', 'D_1': 'computers'})
        self.assertEqual(changed['compatibility']['classroom_only'], ['classroom'])
        self.assertIs(with_course_rooms(data, {}), data)


class TrainingSupervisorTests(unittest.TestCase):
    def test_field_training_shows_its_one_supervisor(self):
        from college_optimizer.adapters.reports.timetable import _training_supervisor

        training = dict(room_free_activity=True, activity_type='field_training', teacher_ids=['T02'])
        self.assertEqual(_training_supervisor(training), 'T02')
        self.assertIsNone(_training_supervisor(dict(training, teacher_ids=['T02', 'T03'])))
        self.assertIsNone(_training_supervisor(dict(training, activity_type='graduation_project')))


class NotOfferedTests(unittest.TestCase):
    def test_every_course_without_a_section_is_listed_with_its_reason(self):
        from types import SimpleNamespace

        from college_optimizer.core.shared.not_offered import not_offered_rows

        data = rooms_fixture()
        data['closed_courses'] = [dict(course_code='L', students=2)]
        data['sections'].append(dict(data['sections'][0], id='M_1', course_code='M', students=4))
        courses = [
            SimpleNamespace(code=c, name=f'name {c}', offered=on)
            for c, on in (('C', True), ('D', True), ('L', True), ('M', True), ('N', True), ('O', False))
        ]
        result = dict(has_solution=True, planned_sections=data['sections'][:2])
        rows = not_offered_rows(courses, data, result)
        self.assertEqual(
            [(r['رقم المادة'], r['عدد الطلبة'], r['السبب']) for r in rows],
            [
                ('L', 2, 'عدد طلبة قليل'),
                ('M', 4, 'لم تتسع لها الجداول'),
                ('N', 0, 'لا يوجد طلبة'),
                ('O', '', 'غير مفعّلة'),
            ],
        )


class NoRoomTests(unittest.TestCase):
    def test_no_room_is_only_for_activities_without_class_meetings(self):
        from college_optimizer.core.shared.errors import InputError
        from college_optimizer.core.shared.sections import with_course_rooms

        data = rooms_fixture()
        data['sections'].append(
            dict(
                id='P',
                course_code='P',
                name_ar='مشروع تخرج',
                status='no_meeting_days',
                room_free_activity=True,
                students=5,
            )
        )
        self.assertEqual(with_course_rooms(data, {'P': 'no_room'})['sections'], data['sections'])
        with self.assertRaisesRegex(InputError, 'no_room is for graduation projects'):
            with_course_rooms(data, {'C': 'no_room'})


class OnlineRoomTests(unittest.TestCase):
    def test_online_moves_a_course_out_of_its_room_and_back(self):
        from college_optimizer.core.shared.sections import with_course_rooms

        data = rooms_fixture()
        online = with_course_rooms(data, {'C': 'online'})
        section = next(s for s in online['sections'] if s['id'] == 'C_1')
        self.assertEqual((section['delivery'], section['room_requirement']), ('online', 'online'))
        back = with_course_rooms(online, {'C': 'classroom'})
        section = next(s for s in back['sections'] if s['id'] == 'C_1')
        self.assertEqual((section['delivery'], section['room_requirement']), ('in_person', 'classroom_only'))
