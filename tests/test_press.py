import json
from contextlib import closing

from desk.http_service import connect_workshop
from tests.http_fixture import FIRST_DRAFT, FIRST_PAGES, WorkshopCase


class TestPress(WorkshopCase):
    def test_freeze_impression(self):
        impression = self.publish()
        self.assertTrue(impression['preflight']['ok'])
        self.assertEqual(impression['request_id'], 'print-1')
        self.assertEqual(impression['preflight']['references'], [
            {'ref_id': 'r', 'expected_source': 'A', 'expected_target': 'X',
             'observed_source': 'A', 'observed_target': 'X', 'problem': None},
        ])
        self.expect(201, 'POST', '/drafts', FIRST_DRAFT)
        self.assertEqual(self.expect(200, 'GET', f"/impressions/{impression['id']}"), impression)
        self.assertEqual(impression['edition']['references'][0]['target'], {'slot': '2', 'marker': 1})
        self.assertEqual(impression['edition']['pages'][1]['paragraphs'][0]['text'], '原练习')
        self.assertEqual(impression['edition']['draft_id'], 'draft-1')
        self.assertEqual(impression['edition']['proof_id'], 'proof-1')

    def test_audit_target_identity(self):
        draft = {**FIRST_DRAFT, 'paragraphs': [*FIRST_DRAFT['paragraphs'], {'id': 'Y', 'text': '旁例'}]}
        pages = [FIRST_PAGES[0], {'slot': '2', 'paragraph_ids': ['X', 'Y']}]
        proof = self.proof(draft, pages)
        key = int(proof['id'].split('-')[1])
        with closing(connect_workshop(self.database)) as db, db:
            raw = db.execute('SELECT material FROM proofs WHERE id = ?', (key,)).fetchone()[0]
            altered = json.loads(raw)
            altered['references'][0]['target']['marker'] = 2
            db.execute('UPDATE proofs SET material = ? WHERE id = ?', (json.dumps(altered), key))
        result = self.expect(409, 'POST', '/impressions', {'proof_id': proof['id'], 'request_id': 'print-bad'})
        self.assertEqual(result['error'], 'preflight_failed')
        self.assertEqual(self.counts('impressions'), (0,))
        good = self.publish(draft, pages, request_id='print-good')
        self.assertEqual(good['preflight']['references'][0]['observed_target'], 'X')
        self.assertEqual(self.counts('impressions'), (1,))

    def test_incomplete_proof_cannot_print(self):
        proof = self.proof(pages=[*FIRST_PAGES, {'slot': '3', 'paragraph_ids': []}])
        key = int(proof['id'].split('-')[1])
        with closing(connect_workshop(self.database)) as db, db:
            raw = db.execute('SELECT material FROM proofs WHERE id = ?', (key,)).fetchone()[0]
            altered = json.loads(raw)
            altered['pages'].pop()
            db.execute('UPDATE proofs SET material = ? WHERE id = ?', (json.dumps(altered), key))
        self.expect(409, 'POST', '/impressions', {'proof_id': proof['id'], 'request_id': 'print-incomplete'})
        self.assertEqual(self.counts('impressions'), (0,))

    def test_historical_payload(self):
        old_draft = {**FIRST_DRAFT, 'paragraphs': [*FIRST_DRAFT['paragraphs'], {'id': 'Y', 'text': '旧附文'}]}
        pages = [FIRST_PAGES[0], {'slot': '2', 'paragraph_ids': ['Y', 'X']}, {'slot': '3', 'paragraph_ids': []}]
        old = self.publish(old_draft, pages)
        before = self.expect(200, 'GET', f"/impressions/{old['id']}")
        new_draft = {**old_draft, 'paragraphs': [
            {'id': 'A', 'text': '新导语'}, {'id': 'Y', 'text': '新附文'}, {'id': 'X', 'text': '新练习'},
        ]}
        new = self.publish(new_draft, pages, request_id='print-2')
        self.assertEqual(new['edition']['references'][0]['target'], {'slot': '2', 'marker': 2})
        self.assertEqual(before['edition']['references'][0]['target'], {'slot': '2', 'marker': 1})
        self.assertNotEqual(new['edition']['draft_id'], before['edition']['draft_id'])
        self.assertNotEqual(new['edition']['proof_id'], before['edition']['proof_id'])
        self.assertEqual(before['edition']['pages'][1]['paragraphs'][0], {'id': 'X', 'text': '原练习', 'marker': 1})
        self.assertEqual(before['edition']['pages'][2], {'slot': '3', 'paragraphs': []})
        self.assertEqual(self.expect(200, 'GET', f"/impressions/{old['id']}"), before)

    def test_unknown_ids(self):
        self.expect(404, 'POST', '/impressions', {'proof_id': 'proof-999', 'request_id': 'unknown'})
        self.expect(404, 'GET', '/impressions/impression-999')
        self.assertEqual(self.counts('impressions'), (0,))
