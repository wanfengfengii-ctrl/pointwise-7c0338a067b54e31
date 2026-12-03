import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from desk.http_service import connect_workshop, serve_workshop


FIRST_DRAFT = {
    'paragraphs': [{'id': 'A', 'text': '翻页练习'}, {'id': 'X', 'text': '原练习'}],
    'references': [{'id': 'r', 'source': 'A', 'target': 'X'}],
}
FIRST_PAGES = [{'slot': '1', 'paragraph_ids': ['A']}, {'slot': '2', 'paragraph_ids': ['X']}]


class Listener:
    def __init__(self, database, role='all', before_reply=None,
                 lesson_scope=None, lesson_policy=None, policy=None):
        self.server = serve_workshop(
            database, role=role, before_reply=before_reply,
            lesson_scope=lesson_scope, lesson_policy=lesson_policy, policy=policy)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop()

    def stop(self):
        if self.thread is None:
            return
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError('HTTP listener did not stop')
        self.thread = None

    def request(self, method, path, payload=None):
        body = None if payload is None else json.dumps(payload).encode('utf-8')
        headers = {} if body is None else {'Content-Type': 'application/json'}
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as conn:
            conn.request(method, path, body=body, headers=headers)
            with conn.getresponse() as response:
                return response.status, json.load(response)


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(TemporaryDirectory())
        self.database = Path(root) / 'workshop.sqlite3'
        self.client = self.listen()

    def listen(self, role='all', before_reply=None):
        return self.enterContext(Listener(self.database, role, before_reply))

    def expect(self, status, method, path, payload=None, *, client=None):
        actual_status, result = (client or self.client).request(method, path, payload)
        self.assertEqual(actual_status, status, (method, path, result))
        return result

    def proof(self, draft=FIRST_DRAFT, pages=FIRST_PAGES, *, client=None):
        saved = self.expect(201, 'POST', '/drafts', draft, client=client)
        return self.expect(201, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': pages}, client=client)

    def publish(self, draft=FIRST_DRAFT, pages=FIRST_PAGES, *, request_id='print-1', client=None):
        proof = self.proof(draft, pages, client=client)
        return self.expect(201, 'POST', '/impressions',
                           {'proof_id': proof['id'], 'request_id': request_id}, client=client)

    def counts(self, *tables):
        allowed = {'drafts', 'proofs', 'impressions', 'copies', 'issue_receipts', 'reading_reviews'}
        self.assertTrue(set(tables) <= allowed)
        with closing(connect_workshop(self.database)) as db:
            return tuple(db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in tables)


def issue_payload(impression_id, request_id='issue-1', reader_id='reader-1'):
    return {'impression_id': impression_id, 'request_id': request_id, 'reader_id': reader_id}
