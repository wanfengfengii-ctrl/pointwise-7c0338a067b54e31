import sqlite3
from dataclasses import asdict, dataclass

from workshop_values import number_key


@dataclass(frozen=True)
class IssueReceipt:
    request_id: str
    copy_id: str
    impression_id: str
    reader_id: str

    def matches(self, impression_id: str, reader_id: str) -> bool:
        return (self.impression_id, self.reader_id) == (impression_id, reader_id)

    def response(self) -> dict:
        return {'copy_id': self.copy_id, 'impression_id': self.impression_id,
                'receipt': asdict(self)}


class ReceiptStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS issue_receipts (
                request_id TEXT PRIMARY KEY NOT NULL,
                copy_key INTEGER NOT NULL UNIQUE REFERENCES copies(id)
            )
        ''')

    def find_by_request(self, request_id: str) -> IssueReceipt | None:
        row = self.db.execute('''
            SELECT receipts.request_id, copies.id, copies.impression_key, copies.reader_id
            FROM issue_receipts AS receipts JOIN copies ON copies.id = receipts.copy_key
            WHERE receipts.request_id = ?
        ''', (request_id,)).fetchone()
        return self._receipt(row)

    def find_by_copy(self, copy_id: str) -> IssueReceipt | None:
        row = self.db.execute('''
            SELECT receipts.request_id, copies.id, copies.impression_key, copies.reader_id
            FROM issue_receipts AS receipts JOIN copies ON copies.id = receipts.copy_key
            WHERE receipts.copy_key = ?
        ''', (number_key(copy_id, 'copy'),)).fetchone()
        return self._receipt(row)

    def save(self, request_id: str, copy_id: str) -> IssueReceipt:
        self.db.execute('INSERT INTO issue_receipts (request_id, copy_key) VALUES (?, ?)',
                        (request_id, number_key(copy_id, 'copy')))
        receipt = self.find_by_request(request_id)
        if receipt is None:
            raise sqlite3.IntegrityError('issue_receipt_missing_after_insert')
        return receipt

    @staticmethod
    def _receipt(row: tuple | None) -> IssueReceipt | None:
        if row is None:
            return None
        return IssueReceipt(row[0], f'copy-{row[1]}', f'impression-{row[2]}', row[3])
