"""Run the whole project: publish the college timetable, then plan the chosen student.

    .venv/bin/python main.py

The student planner runs only when the college optimizer succeeds, so the student's
schedule always comes from the timetable that was just published. Each step still has
its own main.py and PyCharm Run configuration for running it alone.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = (("College optimizer", ROOT / "college_optimizer"),
         ("Student planner", ROOT / "student_optimizer"))


def main():
    for name, folder in STEPS:
        print(f"=== {name} ===", flush=True)
        code = subprocess.run([sys.executable, "main.py"], cwd=folder).returncode
        if code:
            print(f"{name} stopped with exit code {code}.", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
