"""Improve a validated timetable's preferences: fewer student gaps, late meetings and shifts."""



from college_optimizer.core.shared.budget import phase_time
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling import fixed
from college_optimizer.models.records import Data, Result

PLANNING_SHARE = 0.75


def improve_preferences(result: Result, effective: Data, seconds: float, workers: int = 1):
    """Re-time the chosen sections to reduce student gaps, late meetings and shifts.

    Section choice and student membership stay fixed; only times and rooms may move.
    The improved timetable is kept only if it validates and does not score worse;
    otherwise (timeout, memory stop, or error) the first validated timetable is kept.
    """

    result['preference_status'] = 'NOT_RUN'
    if phase_time(seconds) < 1 or not result.get('has_solution'):
        return result
    before = result['validation']
    try:
        improved = fixed.solve_fixed(
            effective, optimize=True, seconds=seconds, hints=result['assignments'], workers=workers
        )
    except (InputError, TimeoutError) as error:
        result['preference_status'] = 'ERROR'
        result['preference_search'] = dict(error=str(error), kept='first_timetable')
        return result
    result['preference_status'] = improved['status']
    accepted = bool(
        improved['has_solution'] and improved['validation']['weighted_score'] <= before['weighted_score']
    )
    if accepted:
        result.update(
            assignments=improved['assignments'],
            validation=improved['validation'],
            objective_bound=improved['objective_bound'],
        )
    result['preference_search'] = dict(
        improved.get('search_statistics', {}),
        accepted=accepted,
        kept='improved_timetable' if accepted else 'first_timetable',
        diagnostics=[] if improved['has_solution'] else improved['diagnostics'],
    )
    result['preference_score_before'] = before['weighted_score']
    result['preference_score_after'] = result['validation']['weighted_score']
    result['preference_metrics_before'] = before['metrics']
    peak = improved.get('search_statistics', {}).get('observed_peak_rss_mb')
    statistics = result.get('search_statistics')
    if statistics is not None and peak is not None:
        statistics['observed_peak_rss_mb'] = max(statistics.get('observed_peak_rss_mb') or 0, peak)
    result['mode'] = result['mode'] + '_then_weighted_optimization'
    return result
