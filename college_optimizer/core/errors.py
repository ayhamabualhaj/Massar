"""Input errors and the small checks every module uses to report them."""


class InputError(ValueError):
    """Report an input problem that prevents the timetable from being built."""


def need(condition: object, message: str) -> None:
    """Raise an input error with the supplied explanation if a required condition fails."""
    if not condition:
        raise InputError(message)


def whole(value: object, minimum: int = 0, maximum: int = 1440) -> bool:
    """Check for an integer within the permitted range, including its endpoints."""
    return type(value) is int and minimum <= value <= maximum
