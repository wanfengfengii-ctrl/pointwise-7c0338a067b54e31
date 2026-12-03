import sqlite3

from desk.copies import get_copy
from reading.page_view import read_copy_marker
from reading.review_log import ReadingReview, ReviewLog
from reading.source_trace import trace_printed_source
from workshop_values import Conflict, MissingRecord


def lookup_copy_reference(db: sqlite3.Connection, copy_id: str, ref_id: str) -> ReadingReview:
    view = get_copy(db, copy_id)
    for reference in view.impression.edition.references:
        if reference.id == ref_id:
            break
    else:
        raise MissingRecord('copy_reference_not_found')

    try:
        source_page, source = read_copy_marker(view, reference.source)
        target_page, target = read_copy_marker(view, reference.target)
    except MissingRecord as exc:
        raise Conflict('printed_reference_coordinate_unavailable') from exc
    if (source.id, target.id) != (reference.source_id, reference.target_id):
        raise Conflict('printed_reference_identity_mismatch')
    review = ReadingReview(
        copy_id, ref_id, source.id, target.id, reference.source, reference.target,
        target, trace_printed_source(source_page), trace_printed_source(target_page),
    )
    with db:
        return ReviewLog(db).append(review)
