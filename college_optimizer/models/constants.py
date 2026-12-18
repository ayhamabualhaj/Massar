"""The fixed words the input and the results use, written once.

These words are saved in JSON files, so their values never change. Code compares against
these names instead of typing the word again: a misspelt name stops the program at once
(NameError), while a misspelt word would silently never match.
"""

# A section's status: it has class times, or it has none (graduation project, field training).
SCHEDULED = 'scheduled'
NO_MEETING_DAYS = 'no_meeting_days'

# Where a run's demand came from (adapters/scenario.py prepare_scenario).
SUPPLIED_COURSE_REQUESTS = 'supplied_course_requests'  # students mode: each student's courses
INTAKE_FORECAST = 'intake_forecast'  # forecast mode: student numbers per major
SECTION_COUNTS = 'section_counts'  # a saved section list (--input)

# The two kinds of course without class times or a room.
GRADUATION_PROJECT = 'graduation_project'
FIELD_TRAINING = 'field_training'
