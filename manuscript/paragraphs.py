from dataclasses import dataclass

from workshop_values import InvalidInput, require_id, require_records


@dataclass(frozen=True)
class Paragraph:
    id: str
    text: str


def parse_paragraphs(value: object) -> tuple[Paragraph, ...]:
    paragraphs = []
    seen = set()
    for item in require_records(value, 'paragraphs'):
        paragraph_id = require_id(item.get('id'), 'paragraph_id')
        text = item.get('text')
        if paragraph_id in seen:
            raise InvalidInput('duplicate_paragraph_id')
        if not isinstance(text, str) or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
            raise InvalidInput('invalid_paragraph_text')
        seen.add(paragraph_id)
        paragraphs.append(Paragraph(paragraph_id, text))
    return tuple(paragraphs)
