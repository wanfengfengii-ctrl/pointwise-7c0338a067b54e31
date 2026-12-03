import sqlite3

from manuscript.paragraphs import parse_paragraphs
from manuscript.references import parse_draft_references
from manuscript.revision_store import RevisionStore
from manuscript.revisions import DraftRevision


def submit_draft(db: sqlite3.Connection, payload: dict) -> DraftRevision:
    paragraphs = parse_paragraphs(payload.get('paragraphs'))
    references = parse_draft_references(payload.get('references'), paragraphs)
    with db:
        return RevisionStore(db).save(paragraphs, references)
