class WorkshopError(Exception):
    pass


class InvalidInput(WorkshopError):
    pass


class MissingRecord(WorkshopError):
    pass


class Conflict(WorkshopError):
    pass


def require_id(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidInput(f'invalid_{field}')
    if any(0xD800 <= ord(character) <= 0xDFFF for character in value):
        raise InvalidInput(f'invalid_{field}')
    return value


def require_records(value: object, field: str) -> list[dict]:
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise InvalidInput(f'invalid_{field}')
    return value


def number_key(identifier: str, prefix: str) -> int | None:
    domain, separator, digits = identifier.partition('-')
    if domain != prefix or not separator or not digits or len(digits) > 19:
        return None
    if digits[0] == '0' or not digits.isascii() or not digits.isdecimal():
        return None
    value = int(digits)
    return value if value <= 2**63 - 1 else None
