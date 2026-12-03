from collections import Counter
from dataclasses import dataclass

from layout.proofs import Proof
from manuscript.revisions import DraftRevision
from press.reference_audit import ReferenceCheck, audit_references


@dataclass(frozen=True)
class PreflightReport:
    ok: bool
    errors: tuple[str, ...]
    references: tuple[ReferenceCheck, ...]

    @classmethod
    def from_record(cls, record: dict) -> 'PreflightReport':
        return cls(record['ok'], tuple(record['errors']),
                   tuple(ReferenceCheck(**check) for check in record['references']))


def inspect_proof(draft: DraftRevision, proof: Proof) -> PreflightReport:
    errors = _inspect_pages(draft, proof)
    if errors:
        return PreflightReport(False, tuple(errors), ())
    checks = audit_references(draft.references, proof.references, proof.pages)
    if [item.id for item in proof.references] != [item.id for item in draft.references]:
        errors.append('projection_sequence_mismatch')
    return PreflightReport(not errors and all(check.problem is None for check in checks),
                           tuple(errors), checks)


def _inspect_pages(draft: DraftRevision, proof: Proof) -> list[str]:
    if draft.id != proof.draft_id:
        return ['proof_draft_mismatch']
    slots = [page.slot for page in proof.plan.pages]
    if (not slots or any(not isinstance(slot, str) or not slot.strip() for slot in slots)
            or len(set(slots)) != len(slots) or slots != [page.slot for page in proof.pages]):
        return ['invalid_page_sequence']
    declared = [member for page in proof.plan.pages for member in page.paragraph_ids]
    if (any(not isinstance(member, str) for member in declared)
            or Counter(declared) != Counter(paragraph.id for paragraph in draft.paragraphs)):
        return ['invalid_declared_placement']
    errors = []
    for planned, actual in zip(proof.plan.pages, proof.pages):
        members = set(planned.paragraph_ids)
        expected = [paragraph for paragraph in draft.paragraphs if paragraph.id in members]
        if len(actual.paragraphs) != len(expected):
            errors.append(f'page_size_mismatch/{planned.slot}')
            continue
        for marker, (printed, original) in enumerate(zip(actual.paragraphs, expected), start=1):
            if ((printed.id, printed.text) != (original.id, original.text)
                    or type(printed.marker) is not int or printed.marker != marker):
                errors.append(f'page_content_mismatch/{planned.slot}/{marker}')
    return errors
