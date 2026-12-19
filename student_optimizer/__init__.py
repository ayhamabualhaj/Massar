"""Plan a student's week from the university timetable that Massar publishes."""
from student_optimizer.adapters.university import load_university_timetable, university_timetable
from student_optimizer.core.planner import plan
from student_optimizer.core.request import parse_request

__all__ = ["load_university_timetable", "parse_request", "plan", "university_timetable"]
