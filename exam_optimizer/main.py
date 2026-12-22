"""Exam planner entry point: python main.py --profile midterm (or final; profiles are in massar_data/input/exams.json)."""

import sys

from exam_optimizer.cli.main import main

if __name__ == '__main__':
    sys.exit(main())
