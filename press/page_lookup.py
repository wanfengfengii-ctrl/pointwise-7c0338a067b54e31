import sqlite3

from layout.markers import NumberedParagraph
from press.edition import FrozenEdition, FrozenPage
from press.impression import Impression, ImpressionStore
from workshop_values import MissingRecord


def get_printed_impression(db: sqlite3.Connection, impression_id: str) -> Impression:
    impression = ImpressionStore(db).get(impression_id)
    if impression is None:
        raise MissingRecord('impression_not_found')
    return impression


def find_printed_page(edition: FrozenEdition, slot: str) -> FrozenPage:
    for page in edition.pages:
        if page.slot == slot:
            return page
    raise MissingRecord('page_not_found')


def find_printed_marker(page: FrozenPage, marker: int) -> NumberedParagraph:
    for paragraph in page.paragraphs:
        if paragraph.marker == marker:
            return paragraph
    raise MissingRecord('marker_not_found')
