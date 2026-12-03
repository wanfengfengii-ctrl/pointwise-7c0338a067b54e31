"""Classroom desk side of the lesson errata flow.

The desk owns one class scope (one old impression + one reference). Lesson
read tickets are prepared before or after the correction is installed; a
finished delivery fixes the receipt with the actually used guidance. The
closure document aggregates every old reading first receipt per paper copy.
"""

import json
import sqlite3
from dataclasses import dataclass

from desk.copies import CopyStore, get_copy
from reading.page_view import read_copy_marker
from workshop_values import (Conflict, InvalidInput, MissingRecord,
                             PendingEvidence, number_key, require_id)

POLICY_RETAIN_OLD = 'retain_old'
POLICY_SWITCH_NEW = 'switch_new'
DEFAULT_POLICY = POLICY_RETAIN_OLD

_POLICY_ALIASES = {
    'retain_old': POLICY_RETAIN_OLD, 'retain-old': POLICY_RETAIN_OLD,
    'retainold': POLICY_RETAIN_OLD, 'retain': POLICY_RETAIN_OLD,
    'keep_old': POLICY_RETAIN_OLD, 'keep-old': POLICY_RETAIN_OLD,
    'keepold': POLICY_RETAIN_OLD, 'keep': POLICY_RETAIN_OLD,
    'old': POLICY_RETAIN_OLD, 'legacy': POLICY_RETAIN_OLD,
    'preserve_old': POLICY_RETAIN_OLD, 'original': POLICY_RETAIN_OLD,
    '保留原读法': POLICY_RETAIN_OLD, '保留旧读法': POLICY_RETAIN_OLD,
    '旧读法': POLICY_RETAIN_OLD, '原读法': POLICY_RETAIN_OLD,
    'switch_new': POLICY_SWITCH_NEW, 'switch-new': POLICY_SWITCH_NEW,
    'switchnew': POLICY_SWITCH_NEW, 'switch': POLICY_SWITCH_NEW,
    'use_new': POLICY_SWITCH_NEW, 'use-new': POLICY_SWITCH_NEW,
    'usenew': POLICY_SWITCH_NEW, 'new': POLICY_SWITCH_NEW,
    'adopt_new': POLICY_SWITCH_NEW, 'adopt-new': POLICY_SWITCH_NEW,
    'updated': POLICY_SWITCH_NEW, 'update': POLICY_SWITCH_NEW,
    'change_new': POLICY_SWITCH_NEW, '改用新版': POLICY_SWITCH_NEW,
    '切换新版': POLICY_SWITCH_NEW, '新读法': POLICY_SWITCH_NEW,
    '新版': POLICY_SWITCH_NEW, '采用新版': POLICY_SWITCH_NEW,
}

_POLICY_KEYS = ('policy', 'lesson_policy', 'caliber', 'mode', 'reading_policy',
                'rule', '口径')


def normalize_policy(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidInput('invalid_lesson_policy')
    key = value.strip().lower().replace('-', '_').replace(' ', '_')
    if key in _POLICY_ALIASES:
        return _POLICY_ALIASES[key]
    if value.strip() in _POLICY_ALIASES:
        return _POLICY_ALIASES[value.strip()]
    raise InvalidInput('invalid_lesson_policy')


def resolve_policy(payload: object = None, query_policy: object = None,
                   server_policy: object = None, stored_policy: object = None) -> str:
    candidates = []
    if isinstance(payload, dict):
        for key in _POLICY_KEYS:
            if key in payload:
                candidates.append(payload[key])
        nested = payload.get('correction')
        if isinstance(nested, dict):
            for key in _POLICY_KEYS:
                if key in nested:
                    candidates.append(nested[key])
    if query_policy is not None:
        candidates.append(query_policy)
    if server_policy is not None:
        candidates.append(server_policy)
    if stored_policy is not None:
        candidates.append(stored_policy)
    for candidate in candidates:
        policy = normalize_policy(candidate)
        if policy is not None:
            return policy
    return DEFAULT_POLICY


def canonical_document(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


@dataclass(frozen=True)
class LessonSettings:
    old_impression_id: str | None
    reference_id: str | None
    policy: str | None
    correction_id: str | None


@dataclass(frozen=True)
class LessonCorrection:
    correction_id: str
    request_id: str
    policy: str
    payload: dict
    response: dict


@dataclass(frozen=True)
class LessonRead:
    id: str
    rowid: int
    request_id: str
    copy_id: str
    reference_id: str
    phase: str
    outcome: str | None
    adopted_impression_id: str | None
    receipt: dict | None

    def view(self) -> dict:
        result = {
            'read_id': self.id,
            'request_id': self.request_id,
            'copy_id': self.copy_id,
            'reference_id': self.reference_id,
            'outcome': self.outcome,
        }
        if self.receipt is not None:
            result['receipt'] = self.receipt
        return result

    def summary(self) -> dict:
        return {
            'read_id': self.id,
            'request_id': self.request_id,
            'copy_id': self.copy_id,
            'reference_id': self.reference_id,
            'phase': self.phase,
            'outcome': self.outcome,
            'adopted_impression_id': self.adopted_impression_id,
            'receipt_id': (self.receipt or {}).get('receipt_id'),
        }


class LessonStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS lesson_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                old_impression_id TEXT,
                reference_id TEXT,
                policy TEXT,
                correction_id TEXT
            )
        ''')
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS lesson_corrections (
                correction_id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                policy TEXT NOT NULL,
                payload TEXT NOT NULL,
                response TEXT NOT NULL
            )
        ''')
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS lesson_reads (
                id INTEGER PRIMARY KEY,
                request_id TEXT NOT NULL UNIQUE,
                copy_key INTEGER NOT NULL REFERENCES copies(id),
                copy_id TEXT NOT NULL,
                reference_id TEXT NOT NULL,
                phase TEXT NOT NULL,
                outcome TEXT,
                adopted_impression_id TEXT,
                receipt_id TEXT,
                receipt_material TEXT
            )
        ''')
        self.db.execute('CREATE INDEX IF NOT EXISTS lesson_reads_ref ON lesson_reads (reference_id, id)')

    def get_settings(self) -> LessonSettings | None:
        row = self.db.execute(
            'SELECT old_impression_id, reference_id, policy, correction_id '
            'FROM lesson_settings WHERE id = 1').fetchone()
        if row is None:
            return None
        return LessonSettings(row[0], row[1], row[2], row[3])

    def bootstrap(self, scope: tuple[str, str] | None, policy: str | None) -> None:
        settings = self.get_settings()
        if settings is None:
            self.db.execute(
                'INSERT INTO lesson_settings (id, old_impression_id, reference_id, policy, correction_id) '
                'VALUES (1, ?, ?, ?, NULL)',
                (scope[0] if scope else None, scope[1] if scope else None, policy))
            return
        if scope is not None:
            if settings.old_impression_id is not None and settings.reference_id is not None \
                    and (settings.old_impression_id, settings.reference_id) != scope:
                raise Conflict('lesson_scope_restart_mismatch')
            if settings.old_impression_id is None or settings.reference_id is None:
                self.db.execute('UPDATE lesson_settings SET old_impression_id = ?, reference_id = ? WHERE id = 1',
                                scope)
        if policy is not None and not settings.policy:
            self.db.execute('UPDATE lesson_settings SET policy = ? WHERE id = 1', (policy,))

    def establish_scope(self, old_impression_id: str, reference_id: str) -> None:
        settings = self.get_settings()
        if settings is None:
            self.db.execute(
                'INSERT INTO lesson_settings (id, old_impression_id, reference_id, policy, correction_id) '
                'VALUES (1, ?, ?, NULL, NULL)', (old_impression_id, reference_id))
        elif settings.old_impression_id is None:
            self.db.execute('UPDATE lesson_settings SET old_impression_id = ?, reference_id = ? WHERE id = 1',
                            (old_impression_id, reference_id))

    def activate(self, old_impression_id: str, reference_id: str, policy: str,
                 correction_id: str) -> None:
        self.db.execute(
            'INSERT INTO lesson_settings (id, old_impression_id, reference_id, policy, correction_id) '
            'VALUES (1, ?, ?, ?, ?) '
            'ON CONFLICT(id) DO UPDATE SET old_impression_id = excluded.old_impression_id, '
            'reference_id = excluded.reference_id, policy = excluded.policy, '
            'correction_id = excluded.correction_id',
            (old_impression_id, reference_id, policy, correction_id))

    def save_correction(self, correction_id: str, request_id: str, policy: str,
                        payload: dict, response: dict) -> None:
        self.db.execute(
            'INSERT INTO lesson_corrections (correction_id, request_id, policy, payload, response) '
            'VALUES (?, ?, ?, ?, ?)',
            (correction_id, request_id, policy,
             json.dumps(payload, ensure_ascii=False), json.dumps(response, ensure_ascii=False)))

    def get_correction(self, correction_id: str) -> LessonCorrection | None:
        row = self.db.execute(
            'SELECT correction_id, request_id, policy, payload, response '
            'FROM lesson_corrections WHERE correction_id = ?', (correction_id,)).fetchone()
        if row is None:
            return None
        return LessonCorrection(row[0], row[1], row[2], json.loads(row[3]), json.loads(row[4]))

    def find_read_by_request(self, request_id: str) -> LessonRead | None:
        row = self.db.execute('SELECT id FROM lesson_reads WHERE request_id = ?',
                              (request_id,)).fetchone()
        return self.get_read(f'read-{row[0]}') if row else None

    def get_read(self, read_id: str) -> LessonRead | None:
        key = number_key(read_id, 'read')
        if key is None:
            return None
        row = self.db.execute(
            '''SELECT id, request_id, copy_id, reference_id, phase, outcome,
                      adopted_impression_id, receipt_material
               FROM lesson_reads WHERE id = ?''', (key,)).fetchone()
        if row is None:
            return None
        receipt = json.loads(row[7]) if row[7] is not None else None
        return LessonRead(f'read-{row[0]}', row[0], row[1], row[2], row[3], row[4],
                          row[5], row[6], receipt)

    def insert_read(self, request_id: str, copy_id: str, copy_key: int,
                    reference_id: str, phase: str) -> LessonRead:
        cursor = self.db.execute(
            '''INSERT INTO lesson_reads
               (request_id, copy_key, copy_id, reference_id, phase)
               VALUES (?, ?, ?, ?, ?)''',
            (request_id, copy_key, copy_id, reference_id, phase))
        return self.get_read(f'read-{cursor.lastrowid}')  # type: ignore[return-value]

    def mark_terminal(self, rowid: int, outcome: str,
                      adopted_impression_id: str | None, receipt: dict | None) -> None:
        receipt_material = json.dumps(receipt, ensure_ascii=False) if receipt is not None else None
        receipt_id = receipt.get('receipt_id') if receipt else None
        self.db.execute(
            '''UPDATE lesson_reads SET outcome = ?, adopted_impression_id = ?,
                   receipt_id = ?, receipt_material = ? WHERE id = ?''',
            (outcome, adopted_impression_id, receipt_id, receipt_material, rowid))

    def list_reads(self) -> tuple[LessonRead, ...]:
        rows = self.db.execute(
            '''SELECT id, request_id, copy_id, reference_id, phase, outcome,
                      adopted_impression_id, receipt_material
               FROM lesson_reads ORDER BY id''').fetchall()
        reads = []
        for row in rows:
            receipt = json.loads(row[7]) if row[7] is not None else None
            reads.append(LessonRead(f'read-{row[0]}', row[0], row[1], row[2], row[3],
                                    row[4], row[5], row[6], receipt))
        return tuple(reads)


def parse_correction_artifact(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise InvalidInput('invalid_correction_artifact')
    document = payload
    nested = payload.get('correction')
    if isinstance(nested, dict):
        document = nested

    correction_id = document.get('correction_id') or payload.get('correction_id')
    correction_id = require_id(correction_id, 'correction_id')

    old = document.get('old') or document.get('old_guidance') or document.get('old_impression')
    new = document.get('new') or document.get('new_guidance') or document.get('new_impression')
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise InvalidInput('invalid_correction_guidance')

    old_id = document.get('old_impression_id') or old.get('impression_id')
    new_id = document.get('new_impression_id') or new.get('impression_id')
    reference_id = document.get('reference_id') or old.get('reference_id') or new.get('reference_id')
    old_id = require_id(old_id, 'old_impression_id')
    new_id = require_id(new_id, 'new_impression_id')
    reference_id = require_id(reference_id, 'reference_id')

    return {
        'correction_id': correction_id,
        'request_id': document.get('request_id') or payload.get('request_id') or '',
        'old_impression_id': old_id,
        'new_impression_id': new_id,
        'reference_id': reference_id,
        'old': old,
        'new': new,
    }


def install_lesson_correction(db: sqlite3.Connection, payload: dict,
                              query_policy: object = None,
                              server_policy: str | None = None) -> dict:
    document = parse_correction_artifact(payload)
    store = LessonStore(db)
    existing = store.get_correction(document['correction_id'])
    if existing is not None:
        if canonical_document(payload) != canonical_document(existing.payload):
            raise Conflict('lesson_correction_replay_conflict')
        return existing.response

    settings = store.get_settings()
    scope = (document['old_impression_id'], document['reference_id'])
    if (settings is not None and settings.old_impression_id is not None
            and (settings.old_impression_id, settings.reference_id) != scope):
        raise Conflict('lesson_scope_conflict')

    policy = resolve_policy(payload, query_policy, server_policy,
                            settings.policy if settings else None)
    response = {
        'correction_id': document['correction_id'],
        'status': 'installed',
        'policy': policy,
        'old_impression_id': document['old_impression_id'],
        'new_impression_id': document['new_impression_id'],
        'reference_id': document['reference_id'],
    }
    with db:
        db.execute('BEGIN IMMEDIATE')
        store.activate(scope[0], scope[1], policy, document['correction_id'])
        store.save_correction(document['correction_id'], document['request_id'],
                              policy, payload, response)
    return response


def _build_old_receipt(view, reference_id: str, receipt_id: str, read: LessonRead) -> dict:
    projection = next((item for item in view.impression.edition.references
                       if item.id == reference_id), None)
    if projection is None:
        raise MissingRecord('copy_reference_not_found')
    _, target_paragraph = read_copy_marker(view, projection.target)
    return {
        'receipt_id': receipt_id,
        'read_id': read.id,
        'request_id': read.request_id,
        'copy_id': read.copy_id,
        'reference_id': reference_id,
        'impression_id': view.impression.id,
        'target_id': target_paragraph.id,
        'target_text': target_paragraph.text,
        'target': {'slot': projection.target.slot, 'marker': projection.target.marker},
    }


def _new_guidance_receipt(document: dict, read: LessonRead) -> dict:
    new = document['new']
    target = new.get('target') if isinstance(new.get('target'), dict) else {}
    target_paragraph = new.get('target_paragraph') if isinstance(new.get('target_paragraph'), dict) else {}
    target_id = new.get('target_id') or target_paragraph.get('id')
    target_text = new.get('target_text')
    if target_text is None:
        target_text = target_paragraph.get('text')
    slot = target.get('slot')
    marker = target.get('marker')
    if type(marker) is not int or isinstance(marker, bool):
        marker = target_paragraph.get('marker')
    return {
        'receipt_id': f'lesson-receipt-{read.rowid}',
        'read_id': read.id,
        'request_id': read.request_id,
        'copy_id': read.copy_id,
        'reference_id': read.reference_id,
        'impression_id': require_id(new.get('impression_id'), 'new_impression_id'),
        'target_id': require_id(target_id, 'target_id'),
        'target_text': require_id(target_text, 'target_text'),
        'target': {'slot': require_id(slot, 'target_slot'), 'marker': marker},
    }


def create_lesson_read(db: sqlite3.Connection, payload: dict) -> dict:
    request_id = require_id(payload.get('request_id'), 'request_id')
    copy_id = require_id(payload.get('copy_id'), 'copy_id')
    reference_id = require_id(payload.get('reference_id'), 'reference_id')

    store = LessonStore(db)
    copy = CopyStore(db).get(copy_id)
    if copy is None:
        raise MissingRecord('copy_not_found')
    view = get_copy(db, copy_id)
    if not any(item.id == reference_id for item in view.impression.edition.references):
        raise MissingRecord('copy_reference_not_found')

    settings = store.get_settings()
    if settings is not None and settings.old_impression_id is not None:
        if reference_id != settings.reference_id or view.impression.id != settings.old_impression_id:
            raise Conflict('lesson_read_out_of_scope')
    phase = 'after' if settings is not None and settings.correction_id is not None else 'before'

    with db:
        db.execute('BEGIN IMMEDIATE')
        original = store.find_read_by_request(request_id)
        if original is not None:
            if (original.copy_id, original.reference_id) != (copy_id, reference_id):
                raise Conflict('lesson_read_request_conflict')
            return original.view()
        current = store.get_settings()
        if current is None or current.old_impression_id is None:
            store.establish_scope(view.impression.id, reference_id)
        elif (current.old_impression_id, current.reference_id) != (view.impression.id, reference_id):
            raise Conflict('lesson_read_out_of_scope')
        read = store.insert_read(request_id, copy_id, number_key(copy_id, 'copy') or 0,
                                 reference_id, phase)
    return read.view()


def get_lesson_read(db: sqlite3.Connection, read_id: str) -> dict:
    read = LessonStore(db).get_read(read_id)
    if read is None:
        raise MissingRecord('lesson_read_not_found')
    return read.view()


def finish_lesson_read(db: sqlite3.Connection, read_id: str, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise InvalidInput('invalid_finish_payload')
    outcome = payload.get('outcome')
    if outcome not in ('delivered', 'unused'):
        raise InvalidInput('invalid_outcome')

    store = LessonStore(db)
    read = store.get_read(read_id)
    if read is None:
        raise MissingRecord('lesson_read_not_found')

    with db:
        db.execute('BEGIN IMMEDIATE')
        read = store.get_read(read_id)  # type: ignore[assignment]
        assert read is not None
        if read.outcome is not None:
            if read.outcome != outcome:
                raise Conflict('lesson_read_outcome_conflict')
            return read.view()

        if outcome == 'unused':
            store.mark_terminal(read.rowid, 'unused', None, None)
            return store.get_read(read_id).view()  # type: ignore[union-attr]

        settings = store.get_settings()
        installed = settings is not None and settings.correction_id is not None
        use_new = read.phase == 'after' or (
            read.phase == 'before' and installed
            and settings.policy == POLICY_SWITCH_NEW)
        receipt_id = f'lesson-receipt-{read.rowid}'
        if use_new:
            if settings is None or not settings.correction_id:
                raise Conflict('lesson_new_guidance_unavailable')
            correction = store.get_correction(settings.correction_id)
            if correction is None:
                raise Conflict('lesson_correction_missing')
            document = parse_correction_artifact(correction.payload)
            receipt = _new_guidance_receipt(document, read)
        else:
            view = get_copy(db, read.copy_id)
            receipt = _build_old_receipt(view, read.reference_id, receipt_id, read)

        store.mark_terminal(read.rowid, 'delivered', receipt['impression_id'], receipt)
        return store.get_read(read_id).view()  # type: ignore[union-attr]


def build_lesson_closure(db: sqlite3.Connection, correction_id: str) -> dict:
    store = LessonStore(db)
    correction = store.get_correction(correction_id)
    if correction is None:
        raise MissingRecord('lesson_correction_not_found')
    settings = store.get_settings()
    if settings is None or settings.correction_id != correction_id:
        raise Conflict('lesson_correction_scope_unbound')

    reads = store.list_reads()
    blocking = [read.id for read in reads
                if read.outcome is None and read.phase == 'before'
                and settings.policy == POLICY_RETAIN_OLD]
    if blocking:
        raise PendingEvidence('lesson_closure_still_open', pending_reads=blocking)

    groups: dict[str, list[dict]] = {}
    for read in reads:
        if (read.outcome == 'delivered' and read.adopted_impression_id == settings.old_impression_id
                and read.receipt is not None):
            groups.setdefault(read.copy_id, []).append(read.receipt)

    def receipt_key(receipt: dict) -> tuple[int, str]:
        suffix = str(receipt.get('receipt_id', '')).rsplit('-', 1)[-1]
        number = int(suffix) if suffix.isascii() and suffix.isdecimal() else 0
        return number, canonical_document(receipt)

    copies = [
        {'copy_id': copy_id, 'receipts': sorted(receipts, key=receipt_key)}
        for copy_id, receipts in sorted(
            groups.items(), key=lambda item: number_key(item[0], 'copy') or 0)
    ]
    return {
        'kind': 'lesson-closure',
        'correction_id': correction_id,
        'request_id': correction.request_id,
        'old_impression_id': settings.old_impression_id,
        'new_impression_id': parse_correction_artifact(correction.payload)['new_impression_id'],
        'reference_id': settings.reference_id,
        'policy': settings.policy,
        'complete': True,
        'pending_reads': [],
        'reads': [read.summary() for read in reads],
        'copies': copies,
    }
