import re

MAX_MINOR = 999_999_999_999
SECOND_APPROVAL_MINOR = 500_000


def parse_amount(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", value):
        raise ValueError("Enter an EGP amount with up to two decimal places, such as 33.33.")
    whole, _, fraction = value.partition(".")
    minor = int(whole) * 100 + int(fraction.ljust(2, "0"))
    if not 0 < minor <= MAX_MINOR:
        raise ValueError("The refund amount must be positive and within the supported range.")
    return minor


def format_amount(minor):
    if minor is None:
        return None
    whole, fraction = divmod(minor, 100)
    return f"{whole}.{fraction:02d}"
