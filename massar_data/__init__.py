"""The data Massar takes from the university database, and the contract it must follow.

from massar_data import load_input
data = load_input()          # massar_data/input/, or $MASSAR_INPUT
"""

from massar_data.adapters.loader import DEFAULT_FOLDER, InputData, InputError, input_folder, load_input
from massar_data.models.contract import SCHEMA_VERSION

__all__ = ['DEFAULT_FOLDER', 'SCHEMA_VERSION', 'InputData', 'InputError', 'input_folder', 'load_input']
