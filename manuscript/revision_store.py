import json
import sqlite3
from dataclasses import asdict

from manuscript.paragraphs import Paragraph
from manuscript.references import DraftReference
from manuscript.revisions import DraftRevision
from workshop_values import number_key


class RevisionStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS drafts (
                id INTEGER PRIMARY KEY,
                paragraphs TEXT NOT NULL,
                draft_refs TEXT NOT NULL
            )
        ''')

    def save(self, paragraphs: tuple[Paragraph, ...], references: tuple[DraftReference, ...]) -> DraftRevision:
        cursor = self.db.execute(
            'INSERT INTO drafts (paragraphs, draft_refs) VALUES (?, ?)',
            (json.dumps([asdict(item) for item in paragraphs]),
             json.dumps([asdict(item) for item in references])),
        )
        return DraftRevision(f'draft-{cursor.lastrowid}', paragraphs, references)

    def get(self, revision_id: str) -> DraftRevision | None:
        row = self.db.execute(
            'SELECT paragraphs, draft_refs FROM drafts WHERE id = ?',
            (number_key(revision_id, 'draft'),),
        ).fetchone()
        if row is None:
            return None
        paragraphs = tuple(Paragraph(**item) for item in json.loads(row[0]))
        references = tuple(DraftReference(**item) for item in json.loads(row[1]))
        return DraftRevision(revision_id, paragraphs, references)
