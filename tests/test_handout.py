from contextlib import closing
from dataclasses import asdict
from http.client import RemoteDisconnected

from desk.http_service import connect_workshop, initialize_workshop
from reading.review_log import ReviewLog
from tests.http_fixture import FIRST_DRAFT, FIRST_PAGES, WorkshopCase, issue_payload


class TestHandout(WorkshopCase):
    def test_unprinted_cannot_issue(self):
        proof = self.proof()
        self.expect(404, 'POST', '/issues', issue_payload(proof['id']))
        self.assertEqual(self.counts('copies', 'issue_receipts'), (0, 0))
        signed = self.expect(201, 'POST', '/impressions', {'proof_id': proof['id'], 'request_id': 'print'})
        issued = self.expect(200, 'POST', '/issues', issue_payload(signed['id']))
        self.assertEqual(issued['impression_id'], signed['id'])
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_issue_replay_after_restart(self):
        signed = self.publish()
        payload = issue_payload(signed['id'])
        receipt = self.expect(200, 'POST', '/issues', payload)
        self.client.stop()
        reopened = self.listen()
        self.assertEqual(self.expect(200, 'POST', '/issues', payload, client=reopened), receipt)
        copy = self.expect(200, 'GET', f"/copies/{receipt['copy_id']}", client=reopened)
        self.assertEqual(copy['receipt'], receipt['receipt'])
        self.assertEqual(copy['pages'], signed['edition']['pages'])
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_request_id_conflict(self):
        signed = self.publish()
        payload = issue_payload(signed['id'])
        first = self.expect(200, 'POST', '/issues', payload)
        result = self.expect(409, 'POST', '/issues', {**payload, 'reader_id': 'different-reader'})
        self.assertEqual(result['error'], 'issue_request_conflict')
        copy = self.expect(200, 'GET', f"/copies/{first['copy_id']}")
        self.assertEqual(copy['reader_id'], payload['reader_id'])
        self.assertEqual(copy['receipt'], first['receipt'])
        self.assertEqual(self.expect(200, 'POST', '/issues', payload), first)
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_other_impression_conflict(self):
        first_impression = self.publish()
        other = self.publish(request_id='print-2')
        payload = issue_payload(first_impression['id'])
        first = self.expect(200, 'POST', '/issues', payload)
        self.expect(409, 'POST', '/issues', {**payload, 'impression_id': other['id']})
        self.assertEqual(self.expect(200, 'POST', '/issues', payload), first)
        copy = self.expect(200, 'GET', f"/copies/{first['copy_id']}")
        self.assertEqual(copy['impression_id'], first_impression['id'])
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_atomic_issue(self):
        signed = self.publish()
        payload = issue_payload(signed['id'])
        with closing(connect_workshop(self.database)) as db, db:
            db.execute('''
                CREATE TRIGGER block_receipt BEFORE INSERT ON issue_receipts
                BEGIN SELECT RAISE(ABORT, 'receipt write blocked'); END
            ''')
        self.expect(500, 'POST', '/issues', payload)
        self.client.stop()
        reopened = self.listen()
        self.assertEqual(self.counts('copies', 'issue_receipts'), (0, 0))
        with closing(connect_workshop(self.database)) as db, db:
            db.execute('DROP TRIGGER block_receipt')
        issued = self.expect(200, 'POST', '/issues', payload, client=reopened)
        copy = self.expect(200, 'GET', f"/copies/{issued['copy_id']}", client=reopened)
        self.assertEqual(copy['receipt'], issued['receipt'])
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_commit_before_reply(self):
        signed = self.publish()
        self.client.stop()
        withheld = []

        def before_reply(path, status, result):
            if path == '/issues' and status == 200:
                withheld.append(result)
                return True
            return False

        listener = self.listen('desk', before_reply)
        payload = issue_payload(signed['id'])
        with self.assertRaises(RemoteDisconnected):
            listener.request('POST', '/issues', payload)
        self.assertEqual(len(withheld), 1)
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))
        listener.stop()
        reopened = self.listen('desk')
        self.assertEqual(self.expect(200, 'POST', '/issues', payload, client=reopened), withheld[0])
        self.assertEqual(self.counts('copies', 'issue_receipts'), (1, 1))

    def test_existing_workshop_after_initialization(self):
        old = self.publish()
        self.publish(request_id='print-2')
        payload = issue_payload(old['id'])
        issue = self.expect(200, 'POST', '/issues', payload)
        copy_id = issue['copy_id']
        review = self.expect(200, 'GET', f'/copies/{copy_id}/references/r')
        self.client.stop()
        initialize_workshop(self.database)
        initialize_workshop(self.database)
        reopened = self.listen()
        proof = self.expect(201, 'POST', '/proofs',
                            {'draft_id': old['edition']['draft_id'], 'pages': FIRST_PAGES}, client=reopened)
        self.assertEqual(proof['pages'], old['edition']['pages'])
        self.assertEqual(self.expect(200, 'GET', f"/impressions/{old['id']}", client=reopened), old)
        self.assertEqual(self.expect(200, 'POST', '/issues', payload, client=reopened), issue)
        with closing(connect_workshop(self.database)) as db:
            self.assertEqual([asdict(item) for item in ReviewLog(db).for_copy(copy_id)], [review])
        self.assertEqual(self.counts('drafts', 'impressions', 'copies', 'issue_receipts', 'reading_reviews'),
                         (2, 2, 1, 1, 1))

    def test_press_listener_stopped(self):
        self.client.stop()
        press = self.listen('press')
        desk = self.listen('desk')
        impression = self.publish(client=press)
        press.stop()
        issue = self.expect(200, 'POST', '/issues', issue_payload(impression['id']), client=desk)
        copy_id = issue['copy_id']
        copy = self.expect(200, 'GET', f'/copies/{copy_id}', client=desk)
        result = self.expect(200, 'GET', f'/copies/{copy_id}/references/r', client=desk)
        self.assertEqual(copy['impression_id'], impression['id'])
        self.assertEqual(result['target_id'], 'X')
        self.assertEqual(result['source_origin']['impression_id'], impression['id'])
        self.assertEqual(result['target_origin']['impression_id'], impression['id'])

    def _issue_old_and_new(self):
        old = self.publish()
        first = self.expect(200, 'POST', '/issues', issue_payload(old['id']))
        new_draft = {
            'paragraphs': [FIRST_DRAFT['paragraphs'][0], {'id': 'Y', 'text': '新版练习'}],
            'references': [{'id': 'r', 'source': 'A', 'target': 'Y'}],
        }
        new = self.publish(new_draft, [FIRST_PAGES[0], {'slot': '2', 'paragraph_ids': ['Y']}], request_id='print-2')
        second = self.expect(200, 'POST', '/issues', issue_payload(new['id'], 'issue-2', 'reader-2'))
        return ((old, first, 'X', '原练习'), (new, second, 'Y', '新版练习'))

    def test_old_copy_keeps_marker_meaning(self):
        for impression, issued, target_id, text in self._issue_old_and_new():
            copy_id = issued['copy_id']
            copy = self.expect(200, 'GET', f'/copies/{copy_id}')
            result = self.expect(200, 'GET', f'/copies/{copy_id}/references/r')
            self.assertEqual(copy['impression_id'], impression['id'])
            self.assertEqual(copy['pages'], impression['edition']['pages'])
            self.assertEqual(copy['receipt'], issued['receipt'])
            self.assertEqual(result['target'], {'slot': '2', 'marker': 1})
            self.assertEqual(result['target_id'], target_id)
            self.assertEqual(result['target_paragraph'], {'id': target_id, 'text': text, 'marker': 1})
            self.assertEqual(result['source_origin']['impression_id'], impression['id'])
            self.assertEqual(result['target_origin']['impression_id'], impression['id'])

    def test_trace_record(self):
        for impression, issued, target_id, text in self._issue_old_and_new():
            copy_id = issued['copy_id']
            result = self.expect(200, 'GET', f'/copies/{copy_id}/references/r')
            with closing(connect_workshop(self.database)) as db:
                records = ReviewLog(db).for_copy(copy_id)
            self.assertEqual([asdict(record) for record in records], [result])
            self.assertEqual((result['copy_id'], result['ref_id'], result['target_id']), (copy_id, 'r', target_id))
            self.assertEqual(result['target_paragraph']['text'], text)
            self.assertEqual(result['source'], {'slot': '1', 'marker': 1})
            self.assertEqual(result['target'], {'slot': '2', 'marker': 1})
            common = {'impression_id': impression['id'], 'draft_id': impression['edition']['draft_id'],
                      'proof_id': impression['edition']['proof_id']}
            self.assertEqual(result['source_origin'], {**common, 'slot': '1'})
            self.assertEqual(result['target_origin'], {**common, 'slot': '2'})
        self.assertEqual(self.counts('reading_reviews'), (2,))

    def test_missing_lookup(self):
        impression = self.publish()
        issued = self.expect(200, 'POST', '/issues', issue_payload(impression['id']))
        copy_id = issued['copy_id']
        self.expect(200, 'GET', f'/copies/{copy_id}/references/r')
        before = self.counts('reading_reviews')
        self.expect(404, 'GET', '/copies/copy-999')
        self.expect(404, 'GET', '/copies/copy-999/references/r')
        self.expect(404, 'GET', f'/copies/{copy_id}/references/unknown')
        self.assertEqual(self.counts('reading_reviews'), before)
