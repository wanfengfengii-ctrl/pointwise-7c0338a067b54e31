from dataclasses import dataclass

from layout.markers import PageCoordinate
from manuscript.references import DraftReference
from workshop_values import InvalidInput


@dataclass(frozen=True)
class ProjectedReference:
    id: str
    source_id: str
    target_id: str
    source: PageCoordinate
    target: PageCoordinate


def project_references(references: tuple[DraftReference, ...], coordinates: dict[str, PageCoordinate]) -> tuple[ProjectedReference, ...]:
    projected = []
    for ref in references:
        source = coordinates.get(ref.source)
        target = coordinates.get(ref.target)
        if source is None or target is None:
            raise InvalidInput('missing_reference_coordinate')
        projected.append(ProjectedReference(ref.id, ref.source, ref.target, source, target))
    return tuple(projected)


def decode_projected_references(items: list[dict]) -> tuple[ProjectedReference, ...]:
    return tuple(
        ProjectedReference(item['id'], item['source_id'], item['target_id'],
                           PageCoordinate(**item['source']), PageCoordinate(**item['target']))
        for item in items
    )
