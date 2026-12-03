from dataclasses import dataclass

from desk.copies import CopyView
from layout.markers import NumberedParagraph, PageCoordinate
from press.edition import FrozenPage
from press.page_lookup import find_printed_marker, find_printed_page


@dataclass(frozen=True)
class ReadingPage:
    impression_id: str
    draft_id: str
    proof_id: str
    page: FrozenPage


def read_copy_page(view: CopyView, slot: str) -> ReadingPage:
    edition = view.impression.edition
    page = find_printed_page(edition, slot)
    return ReadingPage(view.impression.id, edition.draft_id, edition.proof_id, page)


def read_copy_marker(view: CopyView, coordinate: PageCoordinate) -> tuple[ReadingPage, NumberedParagraph]:
    page = read_copy_page(view, coordinate.slot)
    return page, find_printed_marker(page.page, coordinate.marker)
