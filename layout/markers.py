from dataclasses import dataclass

from layout.placement import PlacedPage
from workshop_values import InvalidInput


@dataclass(frozen=True)
class PageCoordinate:
    slot: str
    marker: int


@dataclass(frozen=True)
class NumberedParagraph:
    id: str
    text: str
    marker: int


@dataclass(frozen=True)
class NumberedPage:
    slot: str
    paragraphs: tuple[NumberedParagraph, ...]


def number_pages(pages: tuple[PlacedPage, ...]) -> tuple[NumberedPage, ...]:
    numbered = []
    for page in pages:
        paragraphs = tuple(
            NumberedParagraph(paragraph.id, paragraph.text, marker)
            for marker, paragraph in enumerate(page.paragraphs, start=1)
        )
        numbered.append(NumberedPage(page.slot, paragraphs))
    return tuple(numbered)


def index_paragraph_coordinates(pages: tuple[NumberedPage, ...]) -> dict[str, PageCoordinate]:
    coordinates = {}
    for page in pages:
        for paragraph in page.paragraphs:
            if paragraph.id in coordinates:
                raise InvalidInput('ambiguous_paragraph_coordinate')
            coordinates[paragraph.id] = PageCoordinate(page.slot, paragraph.marker)
    return coordinates


def decode_numbered_paragraphs(items: list[dict]) -> tuple[NumberedParagraph, ...]:
    return tuple(NumberedParagraph(**item) for item in items)
