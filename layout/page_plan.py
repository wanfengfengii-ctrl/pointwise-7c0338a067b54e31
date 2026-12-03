from dataclasses import dataclass

from workshop_values import InvalidInput, require_id, require_records


@dataclass(frozen=True)
class PageSlot:
    slot: str
    paragraph_ids: tuple[str, ...]


@dataclass(frozen=True)
class PagePlan:
    pages: tuple[PageSlot, ...]


def parse_page_plan(value: object) -> PagePlan:
    records = require_records(value, 'pages')
    if not records:
        raise InvalidInput('empty_page_plan')
    seen = set()
    pages = []
    for item in records:
        slot = require_id(item.get('slot'), 'page_slot')
        if slot in seen:
            raise InvalidInput('duplicate_page_slot')
        members = item.get('paragraph_ids')
        if not isinstance(members, list):
            raise InvalidInput('invalid_paragraph_ids')
        ids = tuple(require_id(member, 'paragraph_id') for member in members)
        pages.append(PageSlot(slot, ids))
        seen.add(slot)
    return PagePlan(tuple(pages))
