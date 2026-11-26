"""Masar command-line entry point."""
import sys


def main(argv=None):
    from masar.cli import main as run
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
