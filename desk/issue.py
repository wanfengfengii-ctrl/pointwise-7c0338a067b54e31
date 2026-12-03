import sqlite3

from desk.copies import CopyStore
from desk.receipts import IssueReceipt, ReceiptStore
from desk.stocked_editions import available_impression
from workshop_values import Conflict, require_id


def issue_whole_copy(db: sqlite3.Connection, payload: dict) -> IssueReceipt:
    impression_id = require_id(payload.get('impression_id'), 'impression_id')
    reader_id = require_id(payload.get('reader_id'), 'reader_id')
    request_id = require_id(payload.get('request_id'), 'request_id')
    receipts = ReceiptStore(db)
    with db:
        db.execute('BEGIN IMMEDIATE')
        original = receipts.find_by_request(request_id)
        if original is not None:
            if not original.matches(impression_id, reader_id):
                raise Conflict('issue_request_conflict')
            return original
        impression = available_impression(db, impression_id)
        copy = CopyStore(db).create(impression.id, reader_id)
        return receipts.save(request_id, copy.id)
