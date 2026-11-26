# Follow-up prompt for Astra: v1 review fixes

Copy everything below the line into Astra's session.

---

Good work on v1. A review against the real published timetable confirmed the following:

- You stayed inside `student_optimizer/`.
- All 19 tests pass in under a second.
- The example request returns three schedules in 0.3 s.
- The clash rule, the travel rule and the lexicographic weighting (the bounds hold for every preference kind) are correct, and so is the minimum-cardinality conflict search.
- The loader joins all 74 courses (22 with several sections) and detects labs correctly.

Keep that quality. The review also found the problems below. Fix them in this order.

## Rules (same as before)

- `college_optimizer/` is read-only. Don't edit, import or refactor it.
- Keep `PLAN.md` as the specification. Where a fix changes documented behaviour, update `student_optimizer/README.md` to match.
- Every fix needs at least one new test. Use synthetic data, plus a check against the real published run where it applies.
- Don't commit or push.

## 1. Graduation project and field training are rejected (blocking)

**Problem.** The request `["0612490", "0612312", "0612222", "0302131"]` returns `infeasible` with the message "لا توجد شعبة ذات مواعيد منشورة لمادة مشروع تخرج - علم الحاسوب (0612490)". As a result, every final-year student gets no schedule.

**Cause.** These activities are offered but have no class times. The college optimizer models them as room-free activities. Their codes are listed in `college_optimizer/settings/course_types.json` with kind `graduation_project` or `field_training`, and the published `result.json` may also list them under `room_free_course_codes` or as `*_room_free_*` sections. Check the real run to see exactly how they appear.

**Required behaviour.**

- A requested course of kind `graduation_project` or `field_training` is included in every option as an **untimed activity**:
  - It has no meetings and no campus day.
  - It doesn't affect clashes, travel time or any preference score.
  - Its credit hours count toward the credit limits.
- Show it in the output: in `sections` with an empty meeting list and a clear kind, and in the Arabic summary as, for example, "مشروع التخرج (بدون مواعيد محاضرات)".
- **Field training must be the only course in the request.** If it's combined with anything else, return `invalid` (exit 2) with a clear Arabic message, for example "التدريب الميداني يُسجَّل وحده في الفصل." This matches the college optimizer's rule that field training occupies its own semester.
- A graduation project can be combined with other courses.
- An untimed activity can never be part of a conflict set.
- Courses that have no sections at all and are not these kinds still produce the existing named conflict.

**Tests.** Cover each of these:

- a graduation project plus timed courses returns `ok`, with the project's credits counted
- field training alone returns `ok`
- field training plus another course returns `invalid`
- a real-run smoke request that includes `0612490`

## 2. Misleading explanations for options 2 and 3

**Problem.** In the example run, options 1 and 2 both put the two demanding courses on Sunday. Option 1 correctly says "تحسين هذا التفضيل يتطلب التنازل عن التفضيل الأول". Option 2 says "يتوافر اختيار آخر يحقق هذا التفضيل بدرجة أفضل", which suggests a better schedule exists when it doesn't.

**Cause.** In `explanations.option`, every option after the first falls through to the "another choice is better" branch. That branch compares against `best_possible`, the best score for that preference on its own, so it ignores the trade-off with the other preference.

**Required behaviour.** Explain each unmet preference of options 2 and 3 by comparing it with option 1, using whichever case applies:

- **Same score as option 1:** "مماثل للخيار 1".
- **Worse than option 1:** "الخيار 1 أفضل في هذا التفضيل".
- **Better than option 1:** "أفضل من الخيار 1 في هذا التفضيل". This can happen for preference #2.

Keep "requires giving up preference #1" only when it's provably true: the option's preference-#2 score equals the best preference-#2 score possible while preference #1 stays at its optimum. Keep "هذا أفضل ما تسمح به الشعب المتاحة" for scores that equal the best possible.

Add the score of option 1 to each preference assessment in `options.json`, for example as `compared_to_option_1`, so a future interface can show the comparison.

**Tests.** Build a synthetic timetable whose second option ties option 1 on preference #2, and one where it's worse. Assert the exact wording in each case.

## 3. Durations are written like a clock

**Problem.** The title says "وأطول يوم يمتد 05:00 ساعة".

**Required behaviour.** Write durations in words with correct Arabic number agreement:

| Minutes | Wording |
|---|---|
| 60 | "ساعة واحدة" |
| 120 | "ساعتان" |
| 180 to 600 | "3 ساعات" … "10 ساعات" |
| 11 hours or more | "11 ساعة" |
| 30 | "30 دقيقة" |
| 270 | "4 ساعات و30 دقيقة" |

Use one helper, and use it everywhere a duration appears. Keep clock format (`09:30`) for times of day only. Test the boundary cases in the table.

## 4. Option 3 can be much worse than the others

**Problem.** With "fewest campus days" ranked first, options 1 and 2 use 3 days and option 3 uses 5. The diversity rule forces this because only two genuinely different 3-day schedules exist, but the student isn't told.

**Required behaviour.**

- Keep the option.
- When an option's preference-#1 score is worse than option 1's, start its title with a clear warning, for example "أقل توافقاً مع تفضيلك الأول:", and state the difference in plain words, for example "يتطلب 5 أيام حضور بدلاً من 3".
- Record `worse_on_first_preference: true` in that option's JSON.

**Tests.** Build a synthetic timetable where only one schedule achieves the best preference-#1 score, and assert that the second option is flagged and that its title contains the warning.

## 5. Small cleanups

- Replace the deprecated `num_search_workers` with `num_workers` in `model.solve`.
- Give `solve` a generous safety time limit (for example 10 s per solve) so a malformed input can't hang the CLI. If the limit is reached, keep the current behaviour: raise, and never return an unproven result.

## Finish

Report:

- what changed in each file
- the full test results (number of tests and pass/fail)
- the Arabic output for the bundled `example.request.json`
- the Arabic output for the graduation-project request above
- anything you couldn't fix, and why

Keep the report short.
