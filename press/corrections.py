"""Press-side lesson corrections: register a fixed old->new citation errata
and sign out the per-copy reissue list once the classroom closure basis is in.
"""

import json
import sqlite3
from dataclasses import dataclass

from desk.copies import CopyStore
from press.impression import Impression, ImpressionStore
from press.page_lookup import find_printed_marker, find_printed_page
from workshop_values import (Conflict, InvalidInput, MissingRecord,
                             PendingEvidence, number_key, require_id)

CORRECTION_PREFIX = 'correction'


@dataclass(frozen=True)
class Correction:
    id: str
    request_id: str
    old_impression_id: str
    reference_id: str
    new_impression_id: str
    artifact: dict
    closure: dict | None
    copies: list[dict] | None
    signed: bool


def reference_guidance(impression: Impression, reference_id: str) -> dict:
    """Fixed guidance for one reference inside a frozen signed impression."""
    projection = next((item for item in impression.edition.references
                       if item.id == reference_id), None)
    if projection is None:
        raise MissingRecord('correction_reference_not_found')
    target_page = find_printed_page(impression.edition, projection.target.slot)
    target_paragraph = find_printed_marker(target_page, projection.target.marker)
    return {
        'impression_id': impression.id,
        'proof_id': impression.edition.proof_id,
        'draft_id': impression.edition.draft_id,
        'reference_id': reference_id,
        'source_id': projection.source_id,
        'target_id': projection.target_id,
        'source': {'slot': projection.source.slot, 'marker': projection.source.marker},
        'target': {'slot': projection.target.slot, 'marker': projection.target.marker},
        'target_text': target_paragraph.text,
        'target_paragraph': {
            'id': target_paragraph.id,
            'text': target_paragraph.text,
            'marker': target_paragraph.marker,
        },
    }


def build_correction_artifact(correction_id: str, request_id: str,
                              old_guidance: dict, new_guidance: dict) -> dict:
    return {
        'correction_id': correction_id,
        'request_id': request_id,
        'kind': 'lesson-correction',
        'old_impression_id': old_guidance['impression_id'],
        'new_impression_id': new_guidance['impression_id'],
        'reference_id': old_guidance['reference_id'],
        'old': old_guidance,
        'new': new_guidance,
    }


def canonical_document(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


class CorrectionStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS corrections (
                id INTEGER PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                old_impression_key INTEGER NOT NULL REFERENCES impressions(id),
                reference_id TEXT NOT NULL,
                new_impression_key INTEGER NOT NULL REFERENCES impressions(id),
                artifact TEXT NOT NULL,
                closure TEXT,
                list_material TEXT,
                signed INTEGER NOT NULL DEFAULT 0
            )
        ''')

    def save(self, request_id: str, old_id: str, reference_id: str, new_id: str,
             artifact: dict) -> Correction:
        cursor = self.db.execute(
            '''INSERT INTO corrections
               (request_id, old_impression_key, reference_id, new_impression_key, artifact)
               VALUES (?, ?, ?, ?, ?)''',
            (request_id, number_key(old_id, 'impression'), reference_id,
             number_key(new_id, 'impression'), json.dumps(artifact, ensure_ascii=False)),
        )
        correction_id = f'{CORRECTION_PREFIX}-{cursor.lastrowid}'
        artifact = {**artifact, 'correction_id': correction_id}
        self.db.execute('UPDATE corrections SET artifact = ? WHERE id = ?',
                        (json.dumps(artifact, ensure_ascii=False), cursor.lastrowid))
        return self.get(correction_id)  # type: ignore[return-value]

    def get(self, correction_id: str) -> Correction | None:
        key = number_key(correction_id, CORRECTION_PREFIX)
        if key is None:
            return None
        row = self.db.execute(
            '''SELECT request_id, old_impression_key, reference_id, new_impression_key,
                      artifact, closure, list_material, signed
               FROM corrections WHERE id = ?''', (key,)).fetchone()
        if row is None:
            return None
        artifact = json.loads(row[4])
        closure = json.loads(row[5]) if row[5] is not None else None
        copies = json.loads(row[6]) if row[6] is not None else None
        return Correction(
            id=f'{CORRECTION_PREFIX}-{key}', request_id=row[0],
            old_impression_id=f'impression-{row[1]}', reference_id=row[2],
            new_impression_id=f'impression-{row[3]}', artifact=artifact,
            closure=closure, copies=copies, signed=bool(row[7]),
        )

    def find_by_request(self, request_id: str) -> Correction | None:
        row = self.db.execute('SELECT id FROM corrections WHERE request_id = ?',
                              (request_id,)).fetchone()
        return self.get(f'{CORRECTION_PREFIX}-{row[0]}') if row else None

    def sign(self, correction: Correction, closure: dict, copies: list[dict]) -> None:
        key = number_key(correction.id, CORRECTION_PREFIX)
        self.db.execute(
            'UPDATE corrections SET closure = ?, list_material = ?, signed = 1 WHERE id = ?',
            (json.dumps(closure, ensure_ascii=False),
             json.dumps(copies, ensure_ascii=False), key))


def register_correction(db: sqlite3.Connection, payload: dict) -> dict:
    request_id = require_id(payload.get('request_id'), 'request_id')
    old_impression_id = require_id(payload.get('old_impression_id'), 'old_impression_id')
    reference_id = require_id(payload.get('reference_id'), 'reference_id')
    new_impression_id = require_id(payload.get('new_impression_id'), 'new_impression_id')

    store = CorrectionStore(db)
    original = store.find_by_request(request_id)
    if original is not None:
        if ((original.old_impression_id, original.reference_id,
             original.new_impression_id)
                != (old_impression_id, reference_id, new_impression_id)):
            raise Conflict('correction_request_conflict')
        return original.artifact

    impressions = ImpressionStore(db)
    old_impression = impressions.get(old_impression_id)
    if old_impression is None:
        raise MissingRecord('old_impression_not_found')
    new_impression = impressions.get(new_impression_id)
    if new_impression is None:
        raise MissingRecord('new_impression_not_found')

    old_guidance = reference_guidance(old_impression, reference_id)
    try:
        new_guidance = reference_guidance(new_impression, reference_id)
    except MissingRecord as exc:
        # The new signed edition does not carry the same citation number.
        raise Conflict('correction_reference_missing_in_new_edition') from exc

    if old_guidance['source_id'] != new_guidance['source_id']:
        raise Conflict('correction_source_paragraph_changed')
    if old_guidance['target_id'] == new_guidance['target_id']:
        raise Conflict('correction_target_paragraph_unchanged')

    placeholder = build_correction_artifact('', request_id, old_guidance, new_guidance)
    with db:
        correction = store.save(request_id, old_impression_id, reference_id,
                                new_impression_id, placeholder)
    return correction.artifact


def _coerce_closure(payload: object) -> object:
    """The close body is ``{'closure': ...}``; a bare closure document is also
    accepted so a transferred business piece can be posted verbatim."""
    if isinstance(payload, dict) and 'closure' in payload:
        return payload['closure']
    return payload


def _verify_old_receipt(receipt: object, old_guidance: dict) -> dict:
    if not isinstance(receipt, dict):
        raise InvalidInput('invalid_closure_receipt')
    receipt_id = require_id(receipt.get('receipt_id'), 'receipt_id')
    impression_id = require_id(receipt.get('impression_id'), 'impression_id')
    target_id = require_id(receipt.get('target_id'), 'target_id')
    target_text = receipt.get('target_text')
    target = receipt.get('target')
    if not isinstance(target_text, str) or any(
            0xD800 <= ord(ch) <= 0xDFFF for ch in target_text):
        raise InvalidInput('invalid_receipt_target_text')
    if not isinstance(target, dict):
        raise InvalidInput('invalid_receipt_target')
    slot = require_id(target.get('slot'), 'target_slot')
    marker = target.get('marker')
    if type(marker) is not int or isinstance(marker, bool):
        raise InvalidInput('invalid_receipt_marker')

    if impression_id != old_guidance['impression_id']:
        raise Conflict('closure_receipt_impression_mismatch')
    expected_target = old_guidance['target']
    if (target_id != old_guidance['target_id']
            or target_text != old_guidance['target_paragraph']['text']
            or slot != expected_target['slot'] or marker != expected_target['marker']):
        raise PendingEvidence('closure_receipt_basis_incomplete')
    return dict(receipt)


def _sort_receipts(receipts: list[dict]) -> list[dict]:
    def key(receipt: dict) -> tuple[int, str]:
        receipt_id = str(receipt.get('receipt_id', ''))
        suffix = receipt_id.rsplit('-', 1)[-1]
        number = int(suffix) if suffix.isascii() and suffix.isdecimal() else 0
        return number, canonical_document(receipt)

    return sorted(receipts, key=key)


def close_correction(db: sqlite3.Connection, correction_id: str, payload: object) -> tuple[int, dict]:
    store = CorrectionStore(db)
    correction = store.get(correction_id)
    if correction is None:
        raise MissingRecord('correction_not_found')

    closure = _coerce_closure(payload)

    if correction.signed:
        if isinstance(closure, dict) and canonical_document(closure) == \
                canonical_document(correction.closure):
            return 200, {'correction_id': correction.id,
                         'closure': correction.closure, 'copies': correction.copies}
        raise Conflict('correction_close_replay_conflict')

    if closure is None:
        raise PendingEvidence('closure_evidence_missing')
    if not isinstance(closure, dict):
        raise InvalidInput('invalid_closure')

    closure_correction_id = closure.get('correction_id')
    if not isinstance(closure_correction_id, str) or not closure_correction_id.strip():
        raise InvalidInput('invalid_closure')
    if closure_correction_id != correction.id:
        raise Conflict('closure_correction_mismatch')
    if closure.get('old_impression_id') not in (None, correction.old_impression_id) \
            or closure.get('reference_id') not in (None, correction.reference_id):
        raise Conflict('closure_scope_mismatch')
    if closure.get('complete') is False or closure.get('pending_reads'):
        raise PendingEvidence('closure_still_pending',
                              pending_reads=closure.get('pending_reads') or [])

    raw_groups = closure.get('copies')
    if not isinstance(raw_groups, list):
        raise InvalidInput('invalid_closure_copies')

    old_guidance = correction.artifact['old']
    copies: list[dict] = []
    for group in raw_groups:
        if not isinstance(group, dict):
            raise InvalidInput('invalid_closure_copy_group')
        copy_id = require_id(group.get('copy_id'), 'copy_id')
        raw_receipts = group.get('receipts')
        if not isinstance(raw_receipts, list):
            raise InvalidInput('invalid_closure_receipts')
        receipts = [_verify_old_receipt(item, old_guidance) for item in raw_receipts]
        if not receipts:
            continue
        copy = CopyStore(db).get(copy_id)
        if copy is not None and copy.impression_id != correction.old_impression_id:
            raise Conflict('closure_copy_impression_mismatch')
        copies.append({'copy_id': copy_id, 'receipts': _sort_receipts(receipts)})

    copies.sort(key=lambda group: number_key(group['copy_id'], 'copy') or 0)

    with db:
        store.sign(correction, closure, copies)
    return 200, {'correction_id': correction.id, 'closure': closure, 'copies': copies}


def get_correction_record(db: sqlite3.Connection, correction_id: str) -> tuple[int, dict]:
    correction = CorrectionStore(db).get(correction_id)
    if correction is None:
        raise MissingRecord('correction_not_found')
    if not correction.signed:
        raise PendingEvidence('correction_list_not_signed')
    body = dict(correction.artifact)
    body.update({'closure': correction.closure, 'copies': correction.copies})
    return 200, body
