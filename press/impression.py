import json
import sqlite3
from dataclasses import asdict, dataclass

from layout.proofs import ProofStore
from manuscript.revision_store import RevisionStore
from press.edition import FrozenEdition, decode_edition, encode_edition, freeze_edition
from press.preflight import PreflightReport, inspect_proof
from workshop_values import Conflict, MissingRecord, number_key, require_id


@dataclass(frozen=True)
class Impression:
    id: str
    request_id: str
    edition: FrozenEdition
    preflight: PreflightReport


class ImpressionStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS impressions (
                id INTEGER PRIMARY KEY,
                proof_key INTEGER NOT NULL REFERENCES proofs(id),
                request_id TEXT NOT NULL,
                edition TEXT NOT NULL,
                preflight TEXT NOT NULL
            )
        ''')

    def publish(self, request_id: str, edition: FrozenEdition, report: PreflightReport) -> Impression:
        if not report.ok:
            raise Conflict('preflight_failed')
        cursor = self.db.execute(
            'INSERT INTO impressions (proof_key, request_id, edition, preflight) VALUES (?, ?, ?, ?)',
            (number_key(edition.proof_id, 'proof'), request_id,
             encode_edition(edition), json.dumps(asdict(report))),
        )
        return Impression(f'impression-{cursor.lastrowid}', request_id, edition, report)

    def get(self, impression_id: str) -> Impression | None:
        row = self.db.execute(
            'SELECT request_id, edition, preflight FROM impressions WHERE id = ?',
            (number_key(impression_id, 'impression'),),
        ).fetchone()
        if row is None:
            return None
        return Impression(impression_id, row[0], decode_edition(row[1]),
                          PreflightReport.from_record(json.loads(row[2])))


def sign_impression(db: sqlite3.Connection, payload: dict) -> Impression:
    proof_id = require_id(payload.get('proof_id'), 'proof_id')
    request_id = require_id(payload.get('request_id'), 'request_id')
    proof = ProofStore(db).get(proof_id)
    if proof is None:
        raise MissingRecord('proof_not_found')
    draft = RevisionStore(db).get(proof.draft_id)
    if draft is None:
        raise Conflict('proof_draft_unavailable')
    report = inspect_proof(draft, proof)
    edition = freeze_edition(proof, report)
    with db:
        return ImpressionStore(db).publish(request_id, edition, report)
