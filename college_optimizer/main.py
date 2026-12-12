"""Massar command-line entry point."""
import sys


def main(argv=None):
    from massar.cli.main import main as run
    return run(argv)


if __name__ == "__main__":
    sys.exit(main())
