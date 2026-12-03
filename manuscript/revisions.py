from dataclasses import dataclass

from manuscript.paragraphs import Paragraph
from manuscript.references import DraftReference


@dataclass(frozen=True)
class DraftRevision:
    id: str
    paragraphs: tuple[Paragraph, ...]
    references: tuple[DraftReference, ...]

    def paragraph_by_id(self) -> dict[str, Paragraph]:
        return {paragraph.id: paragraph for paragraph in self.paragraphs}
