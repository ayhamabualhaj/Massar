"""Exam planner entry point: python main.py --type midterm (or final)."""

import sys

from exam_optimizer.cli.main import main

if __name__ == '__main__':
    sys.exit(main())
