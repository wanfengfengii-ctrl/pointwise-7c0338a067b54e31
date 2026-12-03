import sqlite3

from press.impression import Impression, ImpressionStore
from workshop_values import MissingRecord


def available_impression(db: sqlite3.Connection, impression_id: str) -> Impression:
    impression = ImpressionStore(db).get(impression_id)
    if impression is None:
        raise MissingRecord('stocked_impression_not_found')
    return impression
