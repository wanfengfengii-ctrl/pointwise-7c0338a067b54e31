import json
import sqlite3
from dataclasses import asdict, dataclass, replace

from layout.markers import NumberedParagraph, PageCoordinate
from reading.source_trace import ReadingSource
from workshop_values import number_key


@dataclass(frozen=True)
class ReadingReview:
    copy_id: str
    ref_id: str
    source_id: str
    target_id: str
    source: PageCoordinate
    target: PageCoordinate
    target_paragraph: NumberedParagraph
    source_origin: ReadingSource
    target_origin: ReadingSource
    review_id: int | None = None


class ReviewLog:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def initialize(self) -> None:
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS reading_reviews (
                id INTEGER PRIMARY KEY,
                copy_key INTEGER NOT NULL REFERENCES copies(id),
                material TEXT NOT NULL
            )
        ''')
        self.db.execute('CREATE INDEX IF NOT EXISTS reviews_by_copy ON reading_reviews (copy_key, id)')

    def append(self, review: ReadingReview) -> ReadingReview:
        material = asdict(review)
        del material['review_id']
        cursor = self.db.execute('INSERT INTO reading_reviews (copy_key, material) VALUES (?, ?)',
                                 (number_key(review.copy_id, 'copy'), json.dumps(material)))
        return replace(review, review_id=cursor.lastrowid)

    def for_copy(self, copy_id: str) -> tuple[ReadingReview, ...]:
        rows = self.db.execute(
            'SELECT id, material FROM reading_reviews WHERE copy_key = ? ORDER BY id',
            (number_key(copy_id, 'copy'),),
        )
        reviews = []
        for review_id, material in rows:
            record = json.loads(material)
            record['source'] = PageCoordinate(**record['source'])
            record['target'] = PageCoordinate(**record['target'])
            record['target_paragraph'] = NumberedParagraph(**record['target_paragraph'])
            record['source_origin'] = ReadingSource(**record['source_origin'])
            record['target_origin'] = ReadingSource(**record['target_origin'])
            reviews.append(ReadingReview(**record, review_id=review_id))
        return tuple(reviews)
