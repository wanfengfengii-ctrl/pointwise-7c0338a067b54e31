import json
from dataclasses import asdict, dataclass

from layout.markers import NumberedParagraph, decode_numbered_paragraphs
from layout.proofs import Proof
from layout.reference_projection import ProjectedReference, decode_projected_references
from press.preflight import PreflightReport
from workshop_values import Conflict


@dataclass(frozen=True)
class FrozenPage:
    slot: str
    paragraphs: tuple[NumberedParagraph, ...]


@dataclass(frozen=True)
class FrozenEdition:
    proof_id: str
    draft_id: str
    pages: tuple[FrozenPage, ...]
    references: tuple[ProjectedReference, ...]


def freeze_edition(proof: Proof, report: PreflightReport) -> FrozenEdition:
    if not report.ok:
        raise Conflict('preflight_failed')
    pages = tuple(FrozenPage(page.slot, page.paragraphs) for page in proof.pages)
    return FrozenEdition(proof.id, proof.draft_id, pages, proof.references)


def encode_edition(edition: FrozenEdition) -> str:
    return json.dumps(asdict(edition))


def decode_edition(encoded: str) -> FrozenEdition:
    record = json.loads(encoded)
    pages = tuple(FrozenPage(page['slot'], decode_numbered_paragraphs(page['paragraphs']))
                  for page in record['pages'])
    references = decode_projected_references(record['references'])
    return FrozenEdition(record['proof_id'], record['draft_id'], pages, references)
