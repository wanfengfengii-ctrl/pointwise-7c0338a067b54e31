import sqlite3
from dataclasses import asdict, dataclass

from desk.receipts import IssueReceipt, ReceiptStore
from desk.stocked_editions import available_impression
from press.impression import Impression
from workshop_values import Conflict, MissingRecord, number_key


@dataclass(frozen=True)
class IssuedCopy:
    id: str
    impression_id: str
    reader_id: str


@dataclass(frozen=True)
class CopyView:
    copy: IssuedCopy
    impression: Impression
    receipt: IssueReceipt

    def response(self) -> dict:
        return {
            'copy_id': self.copy.id,
            'reader_id': self.copy.reader_id,
            'impression_id': self.copy.impression_id,
            **asdict(self.impression.edition),
            'receipt': asdict(self.receipt),
        }


class CopyStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS copies (
                id INTEGER PRIMARY KEY,
                impression_key INTEGER NOT NULL REFERENCES impressions(id),
                reader_id TEXT NOT NULL
            )
        ''')

    def create(self, impression_id: str, reader_id: str) -> IssuedCopy:
        cursor = self.db.execute('INSERT INTO copies (impression_key, reader_id) VALUES (?, ?)',
                                 (number_key(impression_id, 'impression'), reader_id))
        return IssuedCopy(f'copy-{cursor.lastrowid}', impression_id, reader_id)

    def get(self, copy_id: str) -> IssuedCopy | None:
        row = self.db.execute('SELECT impression_key, reader_id FROM copies WHERE id = ?',
                              (number_key(copy_id, 'copy'),)).fetchone()
        if row is None:
            return None
        return IssuedCopy(copy_id, f'impression-{row[0]}', row[1])


def get_copy(db: sqlite3.Connection, copy_id: str) -> CopyView:
    copy = CopyStore(db).get(copy_id)
    if copy is None:
        raise MissingRecord('copy_not_found')
    receipt = ReceiptStore(db).find_by_copy(copy_id)
    if receipt is None:
        raise Conflict('copy_has_no_issue_receipt')
    impression = available_impression(db, copy.impression_id)
    return CopyView(copy, impression, receipt)
