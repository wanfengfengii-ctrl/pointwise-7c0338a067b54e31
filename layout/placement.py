from dataclasses import dataclass

from layout.page_plan import PagePlan
from manuscript.paragraphs import Paragraph
from manuscript.revisions import DraftRevision
from workshop_values import InvalidInput


@dataclass(frozen=True)
class PlacedPage:
    slot: str
    paragraphs: tuple[Paragraph, ...]


def place_paragraphs(draft: DraftRevision, plan: PagePlan) -> tuple[PlacedPage, ...]:
    draft_ids = draft.paragraph_by_id().keys()
    destinations = {}
    contents: dict[str, list[Paragraph]] = {page.slot: [] for page in plan.pages}
    for page in plan.pages:
        for paragraph_id in page.paragraph_ids:
            if paragraph_id in destinations or paragraph_id not in draft_ids:
                raise InvalidInput('invalid_paragraph_placement')
            destinations[paragraph_id] = page.slot
    if destinations.keys() != draft_ids:
        raise InvalidInput('missing_paragraph_placement')
    for paragraph in draft.paragraphs:
        contents[destinations[paragraph.id]].append(paragraph)
    return tuple(PlacedPage(page.slot, tuple(contents[page.slot])) for page in plan.pages)
