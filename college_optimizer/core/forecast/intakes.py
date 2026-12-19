"""Students per cohort: spread each major's total over its intake cohorts.

The intake table (``data/forecast/intakes.csv``, read by :mod:`college_optimizer.adapters.forecast`) gives each
cohort's past admissions; these weights share out the totals in
``massar_data/input/major_students.json``. Every function returns a new copy of its input.
"""

import copy

from college_optimizer.core.shared.errors import need

Row = dict[str, str]
StudentKey = tuple[str, str, str]
"""(year, semester, major), for example ('2026', '1', 'SE')."""


def _intake_key(row: Row, majors: dict[str, str]) -> StudentKey:
    """(year, semester, major) of one major's row in the intake source."""
    major = majors.get(row['التخصص أو مجموعة التخصصات'])
    need(major is not None, f'Unknown major in intake source: {row["التخصص أو مجموعة التخصصات"]}.')
    return row['السنة المرجعية'], '1' if row['الفصل'] == 'الأول' else '2', major


def intake_counts(intakes: list[Row], program_names: dict[str, str]) -> dict[StudentKey, int | None]:
    """Each cohort's intake from the intake source; an unknown count (غير محدد) is None.

    These counts are weights: :func:`apply_major_totals` scales them to each major's total.
    """
    majors = {name: code for code, name in program_names.items()}
    counts = {}
    for row in intakes:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        key = _intake_key(row, majors)
        need(key not in counts, f'Duplicate major in intake source: {key}.')
        value = row['عدد الطلبة الجدد'].strip()
        need(value == 'غير محدد' or value.isdecimal(), f'{key}: invalid intake count {value!r}.')
        counts[key] = None if value == 'غير محدد' else int(value)
    return counts


def apply_major_totals(
    counts: dict[StudentKey, int | None], totals: dict[str, int]
) -> dict[StudentKey, int | None]:
    """Allocate each major's total across known cohorts using their intake counts as weights.

    Unknown second-semester cohorts stay unknown. Largest remainders preserve the
    exact requested total while making edits deterministic.
    """
    output = copy.deepcopy(counts)
    need(set(totals) == {key[2] for key in output}, 'Major totals do not match student settings.')
    for major, target in totals.items():
        need(type(target) is int and target >= 0, f'{major}: invalid major total.')
        keys = sorted(key for key, value in output.items() if key[2] == major and value is not None)
        need(bool(keys), f'{major}: no known cohorts to receive the major total.')
        weight = sum(output[key] for key in keys)
        need(
            weight > 0 or target == 0,
            f'{major}: positive major total needs a positive cohort weight in the intake source.',
        )
        if target == 0:
            for key in keys:
                output[key] = 0
            continue
        allocations = {key: target * output[key] // weight for key in keys}
        remainder = target - sum(allocations.values())
        order = sorted(keys, key=lambda key: (-(target * output[key] % weight), key))
        for key in order[:remainder]:
            allocations[key] += 1
        output.update(allocations)
    return output


def apply_student_counts(
    intakes: list[Row], counts: dict[StudentKey, int | None], program_names: dict[str, str]
) -> list[Row]:
    """Replace individual-major counts and recalculate displayed totals."""
    output = copy.deepcopy(intakes)
    majors = {name: code for code, name in program_names.items()}
    source_keys = set()
    totals = {}
    for row in output:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        key = _intake_key(row, majors)
        need(key not in source_keys, f'Duplicate major in intake source: {key}.')
        source_keys.add(key)
        need(key in counts, f'Missing student setting for {key}.')
        value = counts[key]
        row['عدد الطلبة الجدد'] = 'غير محدد' if value is None else str(value)
        totals.setdefault(key[:2], []).append(value)
    need(set(counts) == source_keys, f'Unknown student settings: {sorted(set(counts) - source_keys)}.')
    for row in output:
        if row['نوع الصف'] == 'إجمالي الفصل':
            key = (row['السنة المرجعية'], '1' if row['الفصل'] == 'الأول' else '2')
            values = totals[key]
            row['عدد الطلبة الجدد'] = str(sum(values)) if all(v is not None for v in values) else 'غير محدد'
    return output
