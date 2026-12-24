"""The data Massar takes from the university database (input/) and what it publishes (output/).

from massar_data import load_input, output_folder
data = load_input()               # massar_data/input/, or $MASSAR_INPUT, checked against the contract
output_folder('college')          # massar_data/output/college/: the published college timetable
exams = load_exams()              # massar_data/input/exams.json: the exam profiles (midterm, final)
limits = load_limits()            # massar_data/input/limits.json: cores, RAM and time per optimizer
"""

from massar_data.adapters.loader import (
    DEFAULT_FOLDER,
    DEMAND_FILES,
    OUTPUT_FOLDER,
    InputData,
    InputError,
    input_folder,
    load_exams,
    load_input,
    load_limits,
    newer_inputs,
    output_folder,
    usable_cores,
)
from massar_data.models.contract import SCHEMA_VERSION

__all__ = [
    'DEFAULT_FOLDER',
    'DEMAND_FILES',
    'OUTPUT_FOLDER',
    'SCHEMA_VERSION',
    'InputData',
    'InputError',
    'input_folder',
    'load_exams',
    'load_input',
    'load_limits',
    'newer_inputs',
    'output_folder',
    'usable_cores',
]
