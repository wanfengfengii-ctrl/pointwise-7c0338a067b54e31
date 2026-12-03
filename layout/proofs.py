import json
import sqlite3
from dataclasses import asdict, dataclass

from layout.markers import NumberedPage, decode_numbered_paragraphs, index_paragraph_coordinates, number_pages
from layout.page_plan import PagePlan, PageSlot, parse_page_plan
from layout.placement import place_paragraphs
from layout.reference_projection import ProjectedReference, decode_projected_references, project_references
from manuscript.revision_store import RevisionStore
from workshop_values import Conflict, MissingRecord, number_key, require_id


@dataclass(frozen=True)
class Proof:
    id: str
    draft_id: str
    plan: PagePlan
    pages: tuple[NumberedPage, ...]
    references: tuple[ProjectedReference, ...]


class ProofStore:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS proofs (
                id INTEGER PRIMARY KEY,
                draft_key INTEGER NOT NULL REFERENCES drafts(id),
                material TEXT NOT NULL
            )
        ''')

    def save(self, draft_id: str, plan: PagePlan, pages: tuple[NumberedPage, ...],
             references: tuple[ProjectedReference, ...]) -> Proof:
        material = {
            'plan': asdict(plan),
            'pages': [asdict(page) for page in pages],
            'references': [asdict(ref) for ref in references],
        }
        cursor = self.db.execute(
            'INSERT INTO proofs (draft_key, material) VALUES (?, ?)',
            (number_key(draft_id, 'draft'), json.dumps(material)),
        )
        return Proof(f'proof-{cursor.lastrowid}', draft_id, plan, pages, references)

    def get(self, proof_id: str) -> Proof | None:
        row = self.db.execute(
            'SELECT draft_key, material FROM proofs WHERE id = ?',
            (number_key(proof_id, 'proof'),),
        ).fetchone()
        if row is None:
            return None
        try:
            material = json.loads(row[1])
            plan = PagePlan(tuple(
                PageSlot(page['slot'], tuple(page['paragraph_ids']))
                for page in material['plan']['pages']
            ))
            pages = tuple(
                NumberedPage(page['slot'], decode_numbered_paragraphs(page['paragraphs']))
                for page in material['pages']
            )
            references = decode_projected_references(material['references'])
        except (KeyError, TypeError, ValueError) as exc:
            raise Conflict('invalid_proof_material') from exc
        return Proof(proof_id, f'draft-{row[0]}', plan, pages, references)


def create_proof(db: sqlite3.Connection, payload: dict) -> Proof:
    draft_id = require_id(payload.get('draft_id'), 'draft_id')
    plan = parse_page_plan(payload.get('pages'))
    draft = RevisionStore(db).get(draft_id)
    if draft is None:
        raise MissingRecord('draft_not_found')
    placed = place_paragraphs(draft, plan)
    pages = number_pages(placed)
    coordinates = index_paragraph_coordinates(pages)
    references = project_references(draft.references, coordinates)
    with db:
        return ProofStore(db).save(draft_id, plan, pages, references)
