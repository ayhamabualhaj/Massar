"""Public library entry point for selecting and checking one weekly timetable."""
from dataclasses import replace

from student_optimizer.core.checker import verify
from student_optimizer.core.eligibility import NOT_OFFERED, assess
from student_optimizer.core.explanations import all_sections_overlap, conflict, option
from student_optimizer.core.preferences import Week
from student_optimizer.core.request import (
    LEVEL_NAMES,
    LOAD_RULES,
    SHORT_TERM,
    check_credits,
    outside_suggestion,
    resolve_load,
)
from student_optimizer.core.solver import Selection, smallest_conflict, solve
from student_optimizer.models.timetable import COURSE_TYPES


def _schedule(table, request, problem):
    """Optimize the week within the feasible course loads in priority order."""
    week = Week(problem)
    costs = [week.penalty(p, request.demanding) for p in request.preferences]
    ideals = []
    for cost in costs:
        problem.model.minimize(cost)
        solver, _ = solve(problem.model)
        ideals.append(solver.value(cost))

    problem.model.add(costs[0] == ideals[0])
    for cost in costs[1:]:
        problem.model.minimize(cost)
        solver, _ = solve(problem.model)
        problem.model.add(cost == solver.value(cost))

    sections = problem.selected(solver)
    credits = verify(table, request, sections)
    scores = [solver.value(cost) for cost in costs]
    schedule = option(table, request, sections, scores, ideals, credits)
    return dict(status="ok", day_numbering="sunday_first", difficulty=request.difficulty,
                total_credits=credits, options=[schedule])


def _infeasible(codes, detail):
    return dict(status="infeasible", options=[], conflict=dict(courses=codes, explanation=detail))


def _automatic(table, request, offered, academic=None):
    missing = [code for code in request.courses if code not in offered]
    if missing:
        code = missing[0]
        detail = f"المادة المطلوبة {code} ليس لها شعبة منشورة هذا الفصل."
        if academic:
            reason = academic.blocked.get(code, "المادة خارج نطاق خطة التخصص.")
            if code in academic.outside:
                reason = (f"{COURSE_TYPES[academic.outside[code]]}، تُسجَّل خارج جدول الكلية؛ "
                          "احذفها من requested_courses وأضف ساعاتها إلى outside_hours.")
            detail = f"{code}: {reason}"
        return _infeasible([code], detail)
    if not offered:
        return _infeasible([], "لا توجد شعبة منشورة لأي مادة من قائمة أهلية الطالب.")
    available = sum(table.credits[c] for c in offered)
    if request.college_limits:
        # Fewer college hours left than the usual minimum: take all that are offered.
        college = sum(table.credits[c] for c in offered
                      if table.course_types.get(c, "college") == "college")
        low, high = request.college_limits
        if college < low:
            request = replace(request, college_limits=(college, high))
    training = any(c in table.activities and table.activities[c].kind == "field_training"
                   for c in offered)
    if available < request.min_credits and not training:
        detail = (f"المواد المؤهلة المطروحة مجموعها {available} ساعات، "
                  f"والحد الأدنى للفصل {request.min_credits}.")
        return _infeasible([], detail)
    problem = Selection(table, offered, required=request.courses)
    if academic:
        for code in offered:
            for prerequisite in academic.concurrent[code]:
                problem.model.add_implication(
                    problem.enrolled[code], problem.enrolled[prerequisite])
    distance = problem.term_load(table, request)
    # Failed courses (including withdrawals) come before the credit target and the weekly layout.
    retakes = [problem.enrolled[c] for c in offered if c in request.retake_courses]
    solver, feasible = solve(problem.model)
    if not feasible:
        codes = problem.conflicting_requests(solver)
        detail = (f"لا يمكن تكوين جدول من المواد المؤهلة المطروحة ضمن نطاق "
                  f"{request.min_credits}–{request.max_credits} ساعة مع احترام المواعيد والتنقل"
                  " وقاعدة تسجيل التدريب وحده.")
        if codes:
            detail += " المواد المطلوبة التي تمنع ذلك: " + "، ".join(codes) + "."
            if academic:
                for code in codes:
                    if academic.concurrent[code]:
                        partners = "، ".join(academic.concurrent[code])
                        detail += f" يلزم تسجيل {code} مع {partners}."
            if all_sections_overlap(table, codes):
                return dict(status="infeasible", options=[], conflict=conflict(table, codes))
        return _infeasible(codes, detail)
    if retakes:
        problem.model.maximize(sum(retakes))
        solver, _ = solve(problem.model)
        problem.model.add(sum(retakes) == round(solver.objective_value))
    problem.model.minimize(distance)
    solver, _ = solve(problem.model)
    problem.model.add(distance == solver.value(distance))
    return _schedule(table, request, problem)


def _credit_rule(result, request):
    """Record the load rule, the scheduled share and the university hours to add."""
    if not request.load_rule:
        return
    low, high, target = request.term_limits
    college_low, college_high = request.college_limits or (None, None)
    explanation = LOAD_RULES[request.load_rule].format(
        level=LEVEL_NAMES[request.difficulty], low=low, high=high, target=target,
        college_low=college_low, college_high=college_high)
    rule = dict(rule=request.load_rule, explanation=explanation,
                term=dict(min=low, max=high, target=target),
                scheduled=dict(min=request.min_credits, max=request.max_credits,
                               target=request.target_credits),
                remaining_hours=request.remaining_hours)
    if request.college_limits:
        rule["college"] = dict(min=request.college_limits[0], max=request.college_limits[1])
        if request.college_target:
            rule["college"]["target"] = request.target_credits
    if result["status"] == "ok":
        hours = outside_suggestion(request, result["total_credits"])
        if request.outside_hours is None:
            # Never suggest more university hours than the student can still take.
            hours = min(hours, result.get("enrollment", {}).get("university_hours_available", 0))
        rule["university_hours"] = hours
        if result["total_credits"] + hours < low:
            # Too few courses this term for the level's minimum: take all there is, and say so.
            rule["explanation"] += SHORT_TERM.format(hours=result["total_credits"] + hours, low=low)
    result["credit_rule"] = rule


def _outside(table, academic):
    """Related courses without sections here (by name) and open university hours (no names)."""
    related = [dict(code=c, name=table.names[c], credits=table.credits[c], type=kind,
                    type_name=COURSE_TYPES[kind])
               for c, kind in sorted(academic.outside.items()) if kind == "related"]
    university = sum(table.credits[c] for c, kind in academic.outside.items()
                     if kind == "university")
    return related, university


def plan(table, request):
    """Build one timetable from a registration profile or an older fixed course list."""
    if request.program_id is not None:
        academic = assess(table, request)
        if request.remaining_hours is None and request.program_id in table.plan_hours:
            # Hours left to graduate, worked out as the college's demand does, so a student in
            # their final term gets the final-term rule without the database sending it.
            left = table.plan_hours[request.program_id] - academic.completed_hours
            if left > 0:
                request = replace(request, remaining_hours=left)
        request = resolve_load(request, academic.completed_hours)
        result = _automatic(table, request, academic.offered, academic)
        result["enrollment"] = dict(
            program_id=request.program_id, completed_hours=academic.completed_hours,
            previously_enrolled=list(request.previously_enrolled),
            passed_courses=sorted(request.passed_courses), requested_courses=list(request.courses),
            retake_courses=sorted(request.retake_courses),
            eligible_courses=list(academic.eligible),
            offered_eligible_courses=list(academic.offered),
            not_offered_courses=[c for c in academic.eligible
                                 if academic.blocked.get(c) == NOT_OFFERED],
            concurrent_requirements={c: list(v) for c, v in academic.concurrent.items() if v},
            unavailable_reasons=academic.blocked,
            course_types={c: table.course_types.get(c, "college")
                          for c in (*academic.offered, *sorted(request.retake_courses))})
        related, university = _outside(table, academic)
        result["enrollment"].update(outside_eligible_courses=related,
                                    university_hours_available=university)
        _credit_rule(result, request)
        return result
    request = resolve_load(request)
    if request.eligible_courses is None:
        check_credits(table, request)
        problem = Selection(table, request.courses)
        solver, feasible = solve(problem.model)
        if not feasible:
            codes = smallest_conflict(table, request.courses, problem, solver)
            return dict(status="infeasible", options=[], conflict=conflict(table, codes))
        return _schedule(table, request, problem)

    offered = tuple(c for c in request.eligible_courses if table.sections.get(c)
                    or c in table.activities)
    result = _automatic(table, request, offered)
    _credit_rule(result, request)
    result["enrollment"] = dict(eligible_courses=list(request.eligible_courses),
                                previously_enrolled=list(request.previously_enrolled),
                                offered_eligible_courses=list(offered),
                                requested_courses=list(request.courses))
    return result
