"""Public library entry point for selecting and checking one weekly timetable."""
from .checker import verify
from .eligibility import assess
from .explanations import all_sections_overlap, conflict, option
from .model import Selection, smallest_conflict, solve
from .preferences import Week
from .request import check_credits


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
            detail = f"{code}: {reason}"
        return _infeasible([code], detail)
    if not offered:
        return _infeasible([], "لا توجد شعبة منشورة لأي مادة من قائمة أهلية الطالب.")
    available = sum(table.credits[c] for c in offered)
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
    # Failed or withdrawn courses come before the credit target and the weekly layout.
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


def plan(table, request):
    """Build one timetable from a registration profile or an older fixed course list."""
    if request.program_id is not None:
        academic = assess(table, request)
        result = _automatic(table, request, academic.offered, academic)
        result["enrollment"] = dict(
            program_id=request.program_id, completed_hours=academic.completed_hours,
            previously_enrolled=list(request.previously_enrolled),
            passed_courses=sorted(request.passed_courses), requested_courses=list(request.courses),
            retake_courses=sorted(request.retake_courses),
            eligible_courses=list(academic.eligible),
            offered_eligible_courses=list(academic.offered),
            concurrent_requirements={c: list(v) for c, v in academic.concurrent.items() if v},
            unavailable_reasons=academic.blocked)
        return result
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
    result["enrollment"] = dict(eligible_courses=list(request.eligible_courses),
                                previously_enrolled=list(request.previously_enrolled),
                                offered_eligible_courses=list(offered),
                                requested_courses=list(request.courses))
    return result
