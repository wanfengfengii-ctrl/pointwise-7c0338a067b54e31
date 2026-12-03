from dataclasses import dataclass

from manuscript.paragraphs import Paragraph
from workshop_values import InvalidInput, require_id, require_records


@dataclass(frozen=True)
class DraftReference:
    id: str
    source: str
    target: str


def parse_draft_references(value: object, paragraphs: tuple[Paragraph, ...]) -> tuple[DraftReference, ...]:
    paragraph_ids = {paragraph.id for paragraph in paragraphs}
    references = []
    seen = set()
    for item in require_records(value, 'references'):
        ref_id = require_id(item.get('id'), 'reference_id')
        source = require_id(item.get('source'), 'reference_source')
        target = require_id(item.get('target'), 'reference_target')
        if ref_id in seen:
            raise InvalidInput('duplicate_reference_id')
        if not {source, target} <= paragraph_ids:
            raise InvalidInput('unknown_reference_endpoint')
        seen.add(ref_id)
        references.append(DraftReference(ref_id, source, target))
    return tuple(references)
