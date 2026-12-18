"""The timetable engine for both demand modes.

solver.py is the entry point. planning.py chooses between the compact search (slot_planning.py,
used by both real modes), with teacher assignment and the fallback to the previous sections,
and the full search for small inputs (full_search.py). preferences.py then improves the
timetable and room_fit.py moves sections into smaller rooms. fixed.py schedules an approved
section list; checker.py checks every timetable independently; supervision.py chooses project
supervisors after solving.
"""
