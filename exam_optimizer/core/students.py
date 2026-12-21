"""Who sits which exam, counted the way the solver needs it."""

from collections import Counter

from exam_optimizer.models.exams import Exam


def exam_lists(student_courses: dict[str, list[str]], exams: list[Exam]) -> dict[str, tuple[str, ...]]:
    """Each student's exams: their courses that have an exam, sorted. Students with none are left out."""
    codes = {exam.code for exam in exams}
    lists = {}
    for student, courses in student_courses.items():
        own = tuple(sorted(set(courses) & codes))
        if own:
            lists[student] = own
    return lists


def groups(lists: dict[str, tuple[str, ...]]) -> Counter:
    """How many students sit each exact set of exams. Students with the same set share every rule."""
    return Counter(lists.values())


def shared_students(lists: dict[str, tuple[str, ...]]) -> Counter:
    """(exam, exam) -> the students who sit both."""
    pairs = Counter()
    for own in lists.values():
        for i, first in enumerate(own):
            for second in own[i + 1 :]:
                pairs[first, second] += 1
    return pairs
