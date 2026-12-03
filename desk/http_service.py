import argparse
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from desk.copies import CopyStore, get_copy
from desk.issue import issue_whole_copy
from desk.receipts import ReceiptStore
from layout.proofs import ProofStore, create_proof
from manuscript.drafts import submit_draft
from manuscript.revision_store import RevisionStore
from press.impression import ImpressionStore, sign_impression
from press.page_lookup import get_printed_impression
from reading.reference_lookup import lookup_copy_reference
from reading.review_log import ReviewLog
from workshop_values import Conflict, InvalidInput, MissingRecord


ResponseHook = Callable[[str, int, dict], bool]
MAX_BODY_BYTES = 1_000_000


class InvalidJson(Exception):
    pass


def connect_workshop(database: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(database, timeout=5)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_workshop(database: str | Path) -> None:
    with closing(connect_workshop(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        RevisionStore(db).initialize()
        ProofStore(db).initialize()
        ImpressionStore(db).initialize()
        CopyStore(db).initialize()
        ReceiptStore(db).initialize()
        ReviewLog(db).initialize()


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
        if self.command == 'POST':
            if role in ('all', 'press'):
                if parts == ['drafts']:
                    return 201, asdict(submit_draft(db, self._read_object()))
                if parts == ['proofs']:
                    return 201, asdict(create_proof(db, self._read_object()))
                if parts == ['impressions']:
                    return 201, asdict(sign_impression(db, self._read_object()))
            if role in ('all', 'desk') and parts == ['issues']:
                return 200, issue_whole_copy(db, self._read_object()).response()
        if self.command == 'GET':
            if role in ('all', 'press') and len(parts) == 2 and parts[0] == 'impressions':
                return 200, asdict(get_printed_impression(db, unquote(parts[1])))
            if role in ('all', 'desk') and parts and parts[0] == 'copies':
                if len(parts) == 2:
                    return 200, get_copy(db, unquote(parts[1])).response()
                if len(parts) == 4 and parts[2] == 'references':
                    result = lookup_copy_reference(db, unquote(parts[1]), unquote(parts[3]))
                    return 200, asdict(result)
        raise MissingRecord('route_not_found')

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
                 before_reply: ResponseHook | None):
        self.database = database
        self.role = role
        self.before_reply = before_reply
        super().__init__(address, WorkshopRequestHandler)


def serve_workshop(database: str | Path, host: str = '127.0.0.1', port: int = 0,
                   role: str = 'all', *, before_reply: ResponseHook | None = None) -> WorkshopServer:
    if role not in ('all', 'press', 'desk'):
        raise ValueError('invalid listener role')
    initialize_workshop(database)
    return WorkshopServer((host, port), database, role, before_reply)


def main() -> None:
    parser = argparse.ArgumentParser(description='Community reading workshop HTTP service')
    parser.add_argument('--db', required=True, type=Path)
    parser.add_argument('--host', choices=('127.0.0.1',), default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--role', choices=('all', 'press', 'desk'), default='all')
    args = parser.parse_args()
    with serve_workshop(args.db, host=args.host, port=args.port, role=args.role) as server:
        print(f'Listening on http://{args.host}:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
