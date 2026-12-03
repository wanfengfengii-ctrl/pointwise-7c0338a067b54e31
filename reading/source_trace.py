from dataclasses import dataclass

from reading.page_view import ReadingPage


@dataclass(frozen=True)
class ReadingSource:
    impression_id: str
    draft_id: str
    proof_id: str
    slot: str


def trace_printed_source(page: ReadingPage) -> ReadingSource:
    return ReadingSource(page.impression_id, page.draft_id, page.proof_id, page.page.slot)
