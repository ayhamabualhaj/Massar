"""Public library entry point for ranking and checking up to three alternatives."""
from .checker import verify
from .explanations import conflict, option
from .request import check_credits


def plan(table, request):
    """Return the same JSON-compatible response used by the command line."""
    from .model import Selection, smallest_conflict, solve
    from .preferences import Week, exclude_similar

    credits = check_credits(table, request)
    order = {code: index for index, code in enumerate(request.courses)}
    # Untimed activities join every option; only timed courses go to the solver.
    activities = [table.activities[c] for c in request.courses if c in table.activities]
    timed = tuple(c for c in request.courses if c not in table.activities)
    if not timed:
        verify(table, request, activities)
        only = option(table, request, activities, (0, 0), (0, 0), credits, 1)
        return dict(status="ok", total_credits=credits, options=[only])

    problem = Selection(table, timed)
    solver, feasible = solve(problem.model)
    if not feasible:
        codes = smallest_conflict(table, timed, problem, solver)
        return dict(status="infeasible", options=[], conflict=conflict(table, codes))

    week = Week(problem)
    first, second = request.preferences
    primary, _ = week.penalty(first, request.demanding)
    secondary, bound = week.penalty(second, request.demanding)
    problem.model.minimize(secondary)
    solver, _ = solve(problem.model)
    best_secondary = solver.value(secondary)

    # Even one unit of the primary preference outweighs the whole secondary penalty.
    problem.model.minimize((bound + 1) * primary + secondary)
    options = []
    best = reference = None
    for rank in range(1, 4):
        solver, feasible = solve(problem.model)
        if not feasible:
            break
        chosen = problem.selected(solver)
        sections = sorted(chosen + activities, key=lambda s: order[s.code])
        verify(table, request, sections)
        scores = (solver.value(primary), solver.value(secondary))
        if best is None:
            best, reference = (scores[0], best_secondary), scores
        options.append(option(table, request, sections, scores, best, credits, rank,
                              None if rank == 1 else reference))
        exclude_similar(week, chosen)
    return dict(status="ok", total_credits=credits, options=options)
