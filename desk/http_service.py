import argparse
import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from desk.copies import CopyStore, get_copy
from desk.issue import issue_whole_copy
from desk.lesson import (LessonStore, build_lesson_closure,
                         create_lesson_read, finish_lesson_read,
                         get_lesson_read, install_lesson_correction)
from desk.receipts import ReceiptStore
from layout.proofs import ProofStore, create_proof
from manuscript.drafts import submit_draft
from manuscript.revision_store import RevisionStore
from press.corrections import (CorrectionStore, close_correction,
                              get_correction_record, register_correction)
from press.impression import ImpressionStore, sign_impression
from press.page_lookup import get_printed_impression
from reading.reference_lookup import lookup_copy_reference
from reading.review_log import ReviewLog
from workshop_values import (Conflict, InvalidInput, MissingRecord,
                             PendingEvidence)


ResponseHook = Callable[[str, int, dict], bool]
MAX_BODY_BYTES = 1_000_000


class InvalidJson(Exception):
    pass


def connect_workshop(database: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(database, timeout=5)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_workshop(database: str | Path,
                        lesson_scope: tuple[str, str] | None = None,
                        lesson_policy: str | None = None) -> None:
    with closing(connect_workshop(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        RevisionStore(db).initialize()
        ProofStore(db).initialize()
        ImpressionStore(db).initialize()
        CopyStore(db).initialize()
        ReceiptStore(db).initialize()
        ReviewLog(db).initialize()
        CorrectionStore(db).initialize()
        LessonStore(db).initialize()
        LessonStore(db).bootstrap(lesson_scope, lesson_policy)


class WorkshopRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def _handle(self) -> None:
        try:
            with closing(connect_workshop(self.server.database)) as db:
                status, result = self._dispatch(db)
        except InvalidJson as exc:
            status, result = 400, {'error': str(exc)}
        except InvalidInput as exc:
            status, result = 422, {'error': str(exc)}
        except MissingRecord as exc:
            status, result = 404, {'error': str(exc)}
        except Conflict as exc:
            status, result = 409, {'error': str(exc)}
        except PendingEvidence as exc:
            status, result = 202, {'error': exc.code, **exc.details}
        except sqlite3.Error:
            status, result = 500, {'error': 'storage_failure'}

        hook = self.server.before_reply
        if hook is not None and 200 <= status < 300 and hook(self.path, status, result):
            self.close_connection = True
            return
        body = json.dumps(result, ensure_ascii=True).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _dispatch(self, db: sqlite3.Connection) -> tuple[int, dict]:
        try:
            path = urlsplit(self.path).path
        except ValueError as exc:
            raise InvalidJson('invalid_request_target') from exc
        parts = path.split('/')[1:]
        if self.command == 'GET' and parts == ['health']:
            return 200, {'status': 'ready'}
        role = self.server.role
        query = parse_qs(urlsplit(self.path).query)
        query_policy = query.get('policy', [None])[0]
        if self.command == 'POST':
            if role in ('all', 'press'):
                if parts == ['drafts']:
                    return 201, asdict(submit_draft(db, self._read_object()))
                if parts == ['proofs']:
                    return 201, asdict(create_proof(db, self._read_object()))
                if parts == ['impressions']:
                    return 201, asdict(sign_impression(db, self._read_object()))
                if parts == ['corrections']:
                    return 201, register_correction(db, self._read_object())
                if len(parts) == 3 and parts[0] == 'corrections' and parts[2] == 'close':
                    return close_correction(db, unquote(parts[1]), self._read_body_value())
            if role in ('all', 'desk') and parts == ['issues']:
                return 200, issue_whole_copy(db, self._read_object()).response()
            if role in ('all', 'desk'):
                if parts == ['lesson-corrections', 'install']:
                    return 200, install_lesson_correction(
                        db, self._read_object(), query_policy=query_policy,
                        server_policy=self.server.lesson_policy)
                if parts == ['lesson-reads']:
                    return 201, create_lesson_read(db, self._read_object())
                if len(parts) == 3 and parts[0] == 'lesson-reads' and parts[2] == 'finish':
                    return 200, finish_lesson_read(
                        db, unquote(parts[1]), self._read_object())
        if self.command == 'GET':
            if role in ('all', 'press') and len(parts) == 2 and parts[0] == 'impressions':
                return 200, asdict(get_printed_impression(db, unquote(parts[1])))
            if role in ('all', 'press') and len(parts) == 2 and parts[0] == 'corrections':
                return get_correction_record(db, unquote(parts[1]))
            if role in ('all', 'desk') and parts and parts[0] == 'copies':
                if len(parts) == 2:
                    return 200, get_copy(db, unquote(parts[1])).response()
                if len(parts) == 4 and parts[2] == 'references':
                    result = lookup_copy_reference(db, unquote(parts[1]), unquote(parts[3]))
                    return 200, asdict(result)
            if role in ('all', 'desk'):
                if len(parts) == 2 and parts[0] == 'lesson-reads':
                    return 200, get_lesson_read(db, unquote(parts[1]))
                if (len(parts) == 3 and parts[0] == 'lesson-corrections'
                        and parts[2] == 'closure'):
                    return 200, build_lesson_closure(db, unquote(parts[1]))
        raise MissingRecord('route_not_found')

    def _read_body_value(self) -> object:
        """Read a JSON request body of any JSON type (used by /close where
        the documented ``closure`` field may be null)."""
        try:
            size = int(self.headers.get('Content-Length', ''))
        except ValueError as exc:
            raise InvalidJson('invalid_content_length') from exc
        if not 0 < size <= MAX_BODY_BYTES:
            raise InvalidJson('invalid_content_length')
        try:
            return json.loads(self.rfile.read(size).decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise InvalidJson('invalid_json') from exc

    def _read_object(self) -> dict:
        try:
            size = int(self.headers.get('Content-Length', ''))
        except ValueError as exc:
            raise InvalidJson('invalid_content_length') from exc
        if not 0 < size <= MAX_BODY_BYTES:
            raise InvalidJson('invalid_content_length')
        try:
            value = json.loads(self.rfile.read(size).decode('utf-8'))
        except (UnicodeError, ValueError, RecursionError) as exc:
            raise InvalidJson('invalid_json') from exc
        if not isinstance(value, dict):
            raise InvalidJson('expected_json_object')
        return value

    def log_message(self, format: str, *args: object) -> None:
        return


class WorkshopServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], database: str | Path, role: str,
                 before_reply: ResponseHook | None,
                 lesson_scope: tuple[str, str] | None = None,
                 lesson_policy: str | None = None):
        self.database = database
        self.role = role
        self.before_reply = before_reply
        self.lesson_scope = lesson_scope
        self.lesson_policy = lesson_policy
        super().__init__(address, WorkshopRequestHandler)


def serve_workshop(database: str | Path, host: str = '127.0.0.1', port: int = 0,
                   role: str = 'all', *, before_reply: ResponseHook | None = None,
                   lesson_scope: tuple[str, str] | list[str] | None = None,
                   lesson_policy: str | None = None,
                   policy: str | None = None) -> WorkshopServer:
    if role not in ('all', 'press', 'desk'):
        raise ValueError('invalid listener role')
    scope = tuple(lesson_scope) if lesson_scope else None
    if scope is not None and len(scope) != 2:
        raise ValueError('lesson_scope must be OLD_IMPRESSION_ID REFERENCE_ID')
    effective_policy = lesson_policy if lesson_policy is not None else policy
    initialize_workshop(database, lesson_scope=scope, lesson_policy=effective_policy)
    return WorkshopServer((host, port), database, role, before_reply,
                          lesson_scope=scope, lesson_policy=effective_policy)


def main() -> None:
    parser = argparse.ArgumentParser(description='Community reading workshop HTTP service')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--host', choices=('127.0.0.1',), default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--role', choices=('all', 'press', 'desk'), default='all')
    parser.add_argument('--lesson-scope', nargs=2, metavar=('OLD_IMPRESSION_ID', 'REFERENCE_ID'),
                        default=None,
                        help='class scope for the desk listener; reused from the database on restart')
    parser.add_argument('--lesson-policy', choices=('retain_old', 'switch_new'), default=None,
                        help='class-wide caliber for pre-install pending tickets')
    args = parser.parse_args()
    scope = tuple(args.lesson_scope) if args.lesson_scope else None
    lesson_policy = args.lesson_policy or os.environ.get('LESSON_POLICY')
    with serve_workshop(args.db, host=args.host, port=args.port, role=args.role,
                        lesson_scope=scope, lesson_policy=lesson_policy) as server:
        print(f'Listening on http://{args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
