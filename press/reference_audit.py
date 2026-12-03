from collections import defaultdict
from dataclasses import dataclass

from layout.markers import NumberedPage, PageCoordinate
from layout.reference_projection import ProjectedReference
from manuscript.references import DraftReference
from workshop_values import Conflict


@dataclass(frozen=True)
class ReferenceCheck:
    ref_id: str
    expected_source: str | None
    expected_target: str | None
    observed_source: str | None
    observed_target: str | None
    problem: str | None


def audit_references(references: tuple[DraftReference, ...], projected: tuple[ProjectedReference, ...],
                     pages: tuple[NumberedPage, ...]) -> tuple[ReferenceCheck, ...]:
    positions = {
        PageCoordinate(page.slot, paragraph.marker): paragraph.id
        for page in pages for paragraph in page.paragraphs
    }
    by_ref = defaultdict(list)
    for projection in projected:
        if not isinstance(projection.id, str):
            raise Conflict('invalid_proof_reference_id')
        by_ref[projection.id].append(projection)
    checks = []
    for original in references:
        entries = by_ref.pop(original.id, [])
        if len(entries) != 1:
            problem = 'duplicate_projection' if entries else 'missing_projection'
            checks.append(ReferenceCheck(original.id, original.source, original.target, None, None, problem))
            continue
        projection = entries[0]
        source = _read_position(positions, projection.source)
        target = _read_position(positions, projection.target)
        agrees = ((source, target) == (original.source, original.target)
                  and (projection.source_id, projection.target_id) == (original.source, original.target))
        checks.append(ReferenceCheck(original.id, original.source, original.target, source, target,
                                     None if agrees else 'reference_identity_mismatch'))
    for ref_id in by_ref:
        checks.append(ReferenceCheck(ref_id, None, None, None, None, 'unexpected_projection'))
    return tuple(checks)


def _read_position(positions: dict[PageCoordinate, str], coordinate: PageCoordinate) -> str | None:
    if not isinstance(coordinate.slot, str) or type(coordinate.marker) is not int:
        return None
    return positions.get(coordinate)
