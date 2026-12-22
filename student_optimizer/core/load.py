"""How many credit hours a student takes this term: the first-year, regular and final-term rules.

Each rule bounds the whole term. College courses and related courses (calculus, physics, ...)
are scheduled from the university timetable; university courses fill the rest without a time
or a name.
"""
from dataclasses import dataclass, replace

FIRST_YEAR_HOURS = 24
FIRST_YEAR_TERM = (9, 12, 12)
# A first-year student usually takes 6 college (IT) hours, sometimes 3 or 9, and fills
# the rest with easy university courses or a related course such as calculus.
FIRST_YEAR_COLLEGE = (3, 9, 6)
TERM_MIN = 9
# A regular term's hours follow the chosen pace, aiming at the top of the range.
REGULAR_TERMS = {"easy": (9, 12, 12), "medium": (13, 15, 15), "hard": (16, 18, 18)}
# At least 6 of them come from the college, so related courses such as calculus still fit
# under easy's and medium's maximum. The college aim leaves room for one university course
# (3 hours): medium aims at 12 college hours, easy at 9, hard at 15. Related and university
# courses make up the rest of the term.
REGULAR_COLLEGE_MIN = 6
FINAL_TERM_MAX = 21
EASY_FINAL_TERM = (9, 12, 12)
UNIVERSITY_COURSE_HOURS = 3
LOAD_RULES = {
    "first_year": "سنة أولى: 9–12 ساعة للفصل، منها عادة 6 ساعات من مواد الكلية "
                  "والباقي من متطلبات الجامعة أو المواد المساندة مثل التفاضل والتكامل.",
    "final_term": "الفصل الأخير: تسجيل الساعات المتبقية كلها هو الخيار الأمثل.",
    "final_term_easy": "الفصل الأخير بجدول سهل: 9–12 ساعة، ويؤجَّل الباقي.",
    "regular": "فصل عادي بمستوى {level}: {low}–{high} ساعة (الهدف {target})، منها {college_low}–{college_high} "
               "ساعة من مواد الكلية.",
}
SHORT_TERM = " المواد المتاحة هذا الفصل تكفي {hours} ساعة فقط، أقل من الحد الأدنى {low}."


def regular_college(term):
    """(min, max, target) of a regular term's college hours."""
    return REGULAR_COLLEGE_MIN, term[1], term[2] - UNIVERSITY_COURSE_HOURS


@dataclass(frozen=True)
class Load:
    term: tuple[int, int, int]       # (min, max, target) for every course this term
    scheduled: tuple[int, int, int]  # the same for college + related (timed) courses
    college: tuple[int, int] | None  # extra (min, max) on college courses alone
    college_target: bool            # measure the target on college hours instead
    rule: str


def load_limits(difficulty, completed=None, remaining=None, outside=None):
    """Return the term's Load from progress and any chosen university hours (`outside`)."""
    if remaining is not None and remaining <= FINAL_TERM_MAX:
        low = min(TERM_MIN, remaining)
        if difficulty == "easy":
            term = tuple(min(x, remaining) for x in EASY_FINAL_TERM)
            rule = "final_term_easy"
        else:
            term, rule = (low, remaining, remaining), "final_term"
    elif completed is not None and completed < FIRST_YEAR_HOURS:
        term, rule = FIRST_YEAR_TERM, "first_year"
    else:
        term, rule = REGULAR_TERMS[difficulty], "regular"
    low, high, target = term
    shares = {"first_year": FIRST_YEAR_COLLEGE, "regular": regular_college(term)}
    college = shares[rule][:2] if rule in shares else None
    if outside is None:
        if rule == "first_year":
            # Aim for 6 college hours; related courses join only when requested or failed before.
            c_low, _, c_target = FIRST_YEAR_COLLEGE
            return Load(term, (c_low, high, c_target), college, True, rule)
        if rule == "regular":
            # Aim at the college target; related courses still join as the plan needs them, and
            # university hours bring the term up to its minimum and target afterwards.
            return Load(term, (college[0], high, shares[rule][2]), college, True, rule)
        return Load(term, term, None, False, rule)
    if outside >= high:
        raise ValueError(f"ساعات متطلبات الجامعة ({outside}) تملأ الفصل كله "
                         f"(الحد الأقصى {high}).")
    if college:
        # Many university hours leave less room than the usual college minimum.
        college = (min(college[0], high - outside), college[1])
    scheduled = (max(college[0] if college else 0, low - outside), high - outside,
                 max(0, target - outside))
    if college:
        scheduled = (scheduled[0], scheduled[1], max(scheduled[0], scheduled[2]))
    return Load(term, scheduled, college, False, rule)


def resolve_load(request, completed):
    """Apply the term rules once the student's completed hours are known."""
    if not request.automatic_load:
        return request
    load = load_limits(request.difficulty, completed, request.remaining_hours,
                       request.outside_hours)
    low, high, target = load.scheduled
    if request.target_credits is not None:
        bounds = load.college if load.college_target else (low, high)
        if not bounds[0] <= request.target_credits <= bounds[1]:
            raise ValueError(f"هدف الساعات {request.target_credits} خارج نطاق هذا الفصل "
                             f"({bounds[0]}–{bounds[1]}).")
        target = request.target_credits
    return replace(request, min_credits=low, max_credits=high, target_credits=target,
                   load_rule=load.rule, term_limits=load.term, college_limits=load.college,
                   college_target=load.college_target)


def outside_suggestion(request, scheduled_hours):
    """University hours that bring the term to its target, within its limits."""
    if request.outside_hours is not None:
        return request.outside_hours
    low, high, target = request.term_limits
    hours = max(0, min(high - scheduled_hours, max(target, low) - scheduled_hours))
    # University courses are 3 hours: round to whole courses, up when the term allows it.
    whole = -(-hours // UNIVERSITY_COURSE_HOURS) * UNIVERSITY_COURSE_HOURS
    if scheduled_hours + whole > high:
        whole -= UNIVERSITY_COURSE_HOURS
    return max(0, whole)
