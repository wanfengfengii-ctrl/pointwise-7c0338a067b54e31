import unittest
from http.client import RemoteDisconnected
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.correction_day import run_correction_day, seed_v1
from tests.http_fixture import Listener


class CorrectionTestBase(unittest.TestCase):
    def setUp(self):
        self._temp = TemporaryDirectory()
        self.root = Path(self._temp.name)
        self.press_db = self.root / 'press.sqlite3'
        self.desk_db = self.root / 'classroom.sqlite3'
        self.seed = seed_v1(self.press_db, self.desk_db)
        self.old = self.seed['old']
        self.new = self.seed['new']
        self.copies = self.seed['copies']
        self.ref = self.seed['reference_id']

    def tearDown(self):
        self._temp.cleanup()

    def call(self, client, status, method, path, payload=None):
        observed, body = client.request(method, path, payload)
        self.assertEqual(observed, status, (method, path, status, observed, body))
        return body

    def register(self, press, request_id='corr-1', **overrides):
        payload = {
            'request_id': request_id,
            'old_impression_id': self.old['id'],
            'reference_id': self.ref,
            'new_impression_id': self.new['id'],
        }
        payload.update(overrides)
        return self.call(press, 201, 'POST', '/corrections', payload)

    def open_read(self, desk, reader, request_id, *, copy_id=None):
        return self.call(desk, 201, 'POST', '/lesson-reads', {
            'request_id': request_id,
            'copy_id': copy_id or self.copies[reader],
            'reference_id': self.ref,
        })

    def finish(self, desk, read_id, outcome='delivered'):
        return self.call(desk, 200, 'POST', f'/lesson-reads/{read_id}/finish',
                         {'outcome': outcome})

    def closure_path(self, correction_id):
        return f'/lesson-corrections/{correction_id}/closure'

    def close_path(self, correction_id):
        return f'/corrections/{correction_id}/close'


class TestHeadlineScenario(CorrectionTestBase):
    def test_jia_lost_reply_yi_unused_bing_new_list_jia(self):
        lost = {'armed': True}

        def lose_jia_once(path, status, result):
            if (lost['armed'] and status == 200
                    and path.startswith('/lesson-reads/read-1/finish')
                    and isinstance(result, dict)
                    and result.get('copy_id') == self.copies['jia']):
                lost['armed'] = False
                return True
            return False

        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk', before_reply=lose_jia_once) as desk:
            jia = self.open_read(desk, 'jia', 'read-jia')
            self.assertEqual(jia, {'read_id': 'read-1', 'request_id': 'read-jia',
                                   'copy_id': self.copies['jia'], 'reference_id': 'r',
                                   'outcome': None})
            jia_path = f"/lesson-reads/{jia['read_id']}/finish"
            with self.assertRaises(RemoteDisconnected):
                desk.request('POST', jia_path, {'outcome': 'delivered'})
            self.assertFalse(lost['armed'])

            jia_done = self.call(desk, 200, 'POST', jia_path, {'outcome': 'delivered'})
            self.assertEqual(self.call(desk, 200, 'POST', jia_path, {'outcome': 'delivered'}),
                             jia_done)
            self.assertEqual(self.call(desk, 200, 'GET', f"/lesson-reads/{jia['read_id']}"),
                             jia_done)
            receipt = jia_done['receipt']
            self.assertEqual(receipt['receipt_id'], 'lesson-receipt-1')
            self.assertEqual(receipt['impression_id'], self.old['id'])
            self.assertEqual((receipt['target_id'], receipt['target_text'], receipt['target']),
                             ('X', '练习', {'slot': '2', 'marker': 1}))

            status, body = desk.request('POST', jia_path, {'outcome': 'unused'})
            self.assertEqual((status, body['error']), (409, 'lesson_read_outcome_conflict'))

            yi = self.open_read(desk, 'yi', 'read-yi')

            corr = self.register(press)
            self.assertEqual(corr['correction_id'], 'correction-1')
            self.assertEqual(corr['request_id'], 'corr-1')
            self.assertEqual(corr['old']['impression_id'], self.old['id'])
            self.assertEqual(corr['new']['impression_id'], self.new['id'])
            self.assertEqual(corr['old']['source_id'], 'A')
            self.assertEqual(corr['new']['source_id'], 'A')
            self.assertEqual(corr['old']['target_id'], 'X')
            self.assertEqual(corr['new']['target_id'], 'Y')
            self.assertEqual(corr['old']['target'], {'slot': '2', 'marker': 1})
            self.assertEqual(corr['new']['target'], {'slot': '2', 'marker': 1})
            self.assertEqual(corr['old']['target_paragraph'],
                             {'id': 'X', 'text': '练习', 'marker': 1})
            self.assertEqual(corr['new']['target_paragraph'],
                             {'id': 'Y', 'text': '练习', 'marker': 1})
            self.assertEqual(self.register(press), corr)
            status, body = press.request('POST', '/corrections', {
                'request_id': 'corr-1', 'old_impression_id': self.old['id'],
                'reference_id': 'r', 'new_impression_id': 'impression-999'})
            self.assertEqual((status, body['error']), (409, 'correction_request_conflict'))

            installed = self.call(desk, 200, 'POST', '/lesson-corrections/install', corr)
            self.assertEqual(installed, {
                'correction_id': 'correction-1', 'status': 'installed',
                'policy': 'retain_old', 'old_impression_id': self.old['id'],
                'new_impression_id': self.new['id'], 'reference_id': 'r'})
            self.assertEqual(self.call(desk, 200, 'POST',
                                       '/lesson-corrections/install', corr), installed)

            bing = self.open_read(desk, 'bing', 'read-bing')
            press.stop()
            bing_done = self.finish(desk, bing['read_id'])
            self.assertEqual(bing_done['receipt']['impression_id'], self.new['id'])
            self.assertEqual(bing_done['receipt']['target_id'], 'Y')
            self.assertEqual(bing_done['receipt']['target_text'], '练习')
            self.assertEqual(bing_done['receipt']['target'], {'slot': '2', 'marker': 1})

            yi_done = self.finish(desk, yi['read_id'], 'unused')
            self.assertEqual(yi_done['outcome'], 'unused')
            self.assertNotIn('receipt', yi_done)
            self.assertEqual(self.call(desk, 200, 'GET',
                                       f"/lesson-reads/{yi['read_id']}"), yi_done)

            closure = self.call(desk, 200, 'GET', self.closure_path(corr['correction_id']))
            self.assertEqual(closure['correction_id'], corr['correction_id'])
            self.assertEqual([group['copy_id'] for group in closure['copies']],
                             [self.copies['jia']])
            self.assertEqual(closure['copies'][0]['receipts'], [receipt])
            self.assertEqual({item['read_id']: item['outcome'] for item in closure['reads']},
                             {'read-1': 'delivered', 'read-2': 'unused', 'read-3': 'delivered'})

            with Listener(self.press_db, 'press') as press2:
                status, body = press2.request('GET',
                                              f"/corrections/{corr['correction_id']}")
                self.assertEqual(status, 202)
                status, body = press2.request('POST', self.close_path(corr['correction_id']),
                                              {'closure': None})
                self.assertEqual((status, body['error']), (202, 'closure_evidence_missing'))

                closed = self.call(press2, 200, 'POST',
                                    self.close_path(corr['correction_id']),
                                    {'closure': closure})
                self.assertEqual(closed['correction_id'], corr['correction_id'])
                self.assertEqual(closed['closure'], closure)
                self.assertEqual(closed['copies'],
                                 [{'copy_id': self.copies['jia'], 'receipts': [receipt]}])
                self.assertEqual(self.call(press2, 200, 'POST',
                                           self.close_path(corr['correction_id']),
                                           {'closure': closure}), closed)
                record = self.call(press2, 200, 'GET',
                                   f"/corrections/{corr['correction_id']}")
                self.assertEqual(record['copies'], closed['copies'])
                self.assertEqual(record['closure'], closure)
                status, body = press2.request('GET', '/corrections/correction-999')
                self.assertEqual((status, body['error']), (404, 'correction_not_found'))

            lookup = self.call(desk, 200, 'GET',
                               f"/copies/{self.copies['jia']}/references/{self.ref}")
            self.assertEqual((lookup['target_id'], lookup['target_paragraph']['text']),
                             ('X', '练习'))
            self.assertEqual(lookup['target_origin']['impression_id'], self.old['id'])

            desk.stop()
            with Listener(self.desk_db, 'desk') as reopened:
                self.assertEqual(self.call(reopened, 200, 'GET',
                                           f"/lesson-reads/{jia['read_id']}"), jia_done)
                self.assertEqual(self.call(reopened, 200, 'GET',
                                           self.closure_path(corr['correction_id'])), closure)

    def test_example_full_scenario(self):
        observed = run_correction_day(self.root / 'example-press.sqlite3',
                                      self.root / 'example-classroom.sqlite3')
        self.assertEqual(observed['correction_id'], 'correction-1')
        self.assertEqual(observed['signed_copies'][0]['copy_id'], self.copies['jia'])
        self.assertEqual(observed['jia_receipt_id'], 'lesson-receipt-1')
        self.assertEqual(observed['bing_used_impression_id'], self.new['id'])
        self.assertEqual(observed['paper_lookup_target_id'], 'X')


class TestRetainOldCaliber(CorrectionTestBase):
    def test_open_preinstall_ticket_blocks_closure_then_old_delivery_listed(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk') as desk:
            corr = self.register(press)
            jia1 = self.open_read(desk, 'jia', 'read-jia-1')
            jia2 = self.open_read(desk, 'jia', 'read-jia-2')
            yi = self.open_read(desk, 'yi', 'read-yi')

            jia1_done = self.finish(desk, jia1['read_id'])
            jia2_done = self.finish(desk, jia2['read_id'])
            self.assertEqual(jia1_done['receipt']['target_id'], 'X')
            self.assertEqual(jia2_done['receipt']['target_id'], 'X')

            installed = self.call(desk, 200, 'POST',
                                  '/lesson-corrections/install', corr)
            self.assertEqual(installed['policy'], 'retain_old')

            status, body = desk.request('GET', self.closure_path(corr['correction_id']))
            self.assertEqual(status, 202)
            self.assertEqual(body['error'], 'lesson_closure_still_open')
            self.assertEqual(body['pending_reads'], ['read-3'])

            press.stop()
            yi_done = self.finish(desk, yi['read_id'])
            self.assertEqual(yi_done['receipt']['impression_id'], self.old['id'])
            self.assertEqual(yi_done['receipt']['target_id'], 'X')
            self.assertEqual(yi_done['receipt']['receipt_id'], 'lesson-receipt-3')

            closure = self.call(desk, 200, 'GET', self.closure_path(corr['correction_id']))
            groups = {group['copy_id']: group['receipts'] for group in closure['copies']}
            self.assertEqual(list(groups), [self.copies['jia'], self.copies['yi']])
            self.assertEqual([r['receipt_id'] for r in groups[self.copies['jia']]],
                             ['lesson-receipt-1', 'lesson-receipt-2'])
            self.assertEqual([r['receipt_id'] for r in groups[self.copies['yi']]],
                             ['lesson-receipt-3'])

            with Listener(self.press_db, 'press') as press2:
                closed = self.call(press2, 200, 'POST',
                                   self.close_path(corr['correction_id']),
                                   {'closure': closure})
            self.assertEqual(closed['copies'], closure['copies'])
            self.assertEqual(len(closed['copies'][0]['receipts']), 2)

    def test_same_request_id_same_params_replays_create(self):
        with Listener(self.desk_db, 'desk') as desk:
            first = self.open_read(desk, 'jia', 'dup-request')
            again = self.open_read(desk, 'jia', 'dup-request')
            self.assertEqual(first, again)
            status, body = desk.request('POST', '/lesson-reads', {
                'request_id': 'dup-request', 'copy_id': self.copies['yi'],
                'reference_id': self.ref})
            self.assertEqual((status, body['error']), (409, 'lesson_read_request_conflict'))


class TestSwitchNewCaliber(CorrectionTestBase):
    def test_new_only_pending_ticket_does_not_block_signout(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk', lesson_policy='switch_new') as desk:
            corr = self.register(press)
            jia = self.open_read(desk, 'jia', 'read-jia')
            jia_done = self.finish(desk, jia['read_id'])
            self.assertEqual(jia_done['receipt']['impression_id'], self.old['id'])

            yi = self.open_read(desk, 'yi', 'read-yi')
            installed = self.call(desk, 200, 'POST', '/lesson-corrections/install', corr)
            self.assertEqual(installed['policy'], 'switch_new')

            closure = self.call(desk, 200, 'GET', self.closure_path(corr['correction_id']))
            self.assertEqual([g['copy_id'] for g in closure['copies']], [self.copies['jia']])
            self.assertEqual(closure['pending_reads'], [])

            closed = self.call(press, 200, 'POST', self.close_path(corr['correction_id']),
                               {'closure': closure})
            self.assertEqual([g['copy_id'] for g in closed['copies']], [self.copies['jia']])
            original = dict(closed)

            yi_done = self.finish(desk, yi['read_id'])
            self.assertEqual(yi_done['receipt']['impression_id'], self.new['id'])
            self.assertEqual(yi_done['receipt']['target_id'], 'Y')

            closure_after = self.call(desk, 200, 'GET',
                                      self.closure_path(corr['correction_id']))
            self.assertEqual([g['copy_id'] for g in closure_after['copies']],
                             [self.copies['jia']])

            status, body = press.request('POST', self.close_path(corr['correction_id']),
                                         {'closure': closure_after})
            self.assertEqual((status, body['error']),
                             (409, 'correction_close_replay_conflict'))
            replay = self.call(press, 200, 'POST', self.close_path(corr['correction_id']),
                               {'closure': closure})
            self.assertEqual(replay, original)
            record = self.call(press, 200, 'GET',
                               f"/corrections/{corr['correction_id']}")
            self.assertEqual(record['copies'], original['copies'])

    def test_policy_can_be_supplied_in_install_body(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk') as desk:
            corr = self.register(press)
            yi = self.open_read(desk, 'yi', 'read-yi')
            installed = self.call(desk, 200, 'POST', '/lesson-corrections/install',
                                  {**corr, 'policy': 'switch_new'})
            self.assertEqual(installed['policy'], 'switch_new')
            done = self.finish(desk, yi['read_id'])
            self.assertEqual(done['receipt']['impression_id'], self.new['id'])
            self.assertEqual(done['receipt']['target_id'], 'Y')


class TestValidationAndErrors(CorrectionTestBase):
    def test_invalid_fields_422(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk') as desk:
            for payload in ({}, {'request_id': ''}, {'request_id': 7},
                            {'request_id': 'c', 'old_impression_id': 'impression-1',
                             'reference_id': 'r', 'new_impression_id': ''}):
                status, body = press.request('POST', '/corrections', payload)
                self.assertEqual(status, 422, (payload, status, body))
            status, body = desk.request('POST', '/lesson-reads', {})
            self.assertEqual(status, 422)
            jia = self.open_read(desk, 'jia', 'read-jia')
            status, body = desk.request('POST', f"/lesson-reads/{jia['read_id']}/finish",
                                        {'outcome': 'reported'})
            self.assertEqual((status, body['error']), (422, 'invalid_outcome'))
            status, body = desk.request('POST', '/lesson-corrections/install',
                                        {'correction_id': 'correction-1'})
            self.assertEqual(status, 422)
            corr = self.register(press)
            status, body = press.request('POST',
                                         f"/corrections/{corr['correction_id']}/close",
                                         {'closure': 'not-an-object'})
            self.assertEqual((status, body['error']), (422, 'invalid_closure'))
            status, body = press.request('POST',
                                         f"/corrections/{corr['correction_id']}/close",
                                         {'closure': {'correction_id': 7}})
            self.assertEqual((status, body['error']), (422, 'invalid_closure'))

    def test_unknown_resources_404(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk') as desk:
            status, body = press.request('POST', '/corrections', {
                'request_id': 'c-x', 'old_impression_id': 'impression-999',
                'reference_id': 'r', 'new_impression_id': self.new['id']})
            self.assertEqual((status, body['error']), (404, 'old_impression_not_found'))
            status, body = press.request('POST', '/corrections', {
                'request_id': 'c-y', 'old_impression_id': self.old['id'],
                'reference_id': 'r', 'new_impression_id': 'proof-1'})
            self.assertEqual(status, 404)
            status, body = press.request('GET', '/corrections/correction-999')
            self.assertEqual(status, 404)
            status, body = press.request('POST', '/corrections/correction-999/close',
                                         {'closure': None})
            self.assertEqual(status, 404)
            status, body = desk.request('GET', '/lesson-reads/read-999')
            self.assertEqual(status, 404)
            status, body = desk.request('POST', '/lesson-reads/read-999/finish',
                                        {'outcome': 'unused'})
            self.assertEqual(status, 404)
            status, body = desk.request('GET', '/lesson-corrections/correction-999/closure')
            self.assertEqual(status, 404)
            status, body = desk.request('POST', '/lesson-reads', {
                'request_id': 'r-bad-copy', 'copy_id': 'copy-999', 'reference_id': 'r'})
            self.assertEqual((status, body['error']), (404, 'copy_not_found'))

    def test_eligibility_and_cross_piece_conflicts_409(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk') as desk:
            status, body = press.request('POST', '/corrections', {
                'request_id': 'corr-same', 'old_impression_id': self.old['id'],
                'reference_id': 'r', 'new_impression_id': self.old['id']})
            self.assertEqual((status, body['error']),
                             (409, 'correction_target_paragraph_unchanged'))

            draft = self.call(press, 201, 'POST', '/drafts', {
                'paragraphs': [{'id': 'A', 'text': '翻页练习'},
                               {'id': 'A2', 'text': '换源导语'},
                               {'id': 'Y', 'text': '练习'}],
                'references': [{'id': 'r', 'source': 'A2', 'target': 'Y'}]})
            proof = self.call(press, 201, 'POST', '/proofs', {
                'draft_id': draft['id'],
                'pages': [{'slot': '1', 'paragraph_ids': ['A', 'A2']},
                          {'slot': '2', 'paragraph_ids': ['Y']}]})
            changed_source = self.call(press, 201, 'POST', '/impressions',
                                        {'proof_id': proof['id'], 'request_id': 'sign-a2'})
            status, body = press.request('POST', '/corrections', {
                'request_id': 'corr-source', 'old_impression_id': self.old['id'],
                'reference_id': 'r', 'new_impression_id': changed_source['id']})
            self.assertEqual((status, body['error']),
                             (409, 'correction_source_paragraph_changed'))

            corr = self.register(press, request_id='corr-main')
            other = self.register(press, request_id='corr-other')
            status, body = press.request('POST', self.close_path(corr['correction_id']),
                                        {'closure': {'correction_id': other['correction_id']}})
            self.assertEqual((status, body['error']),
                             (409, 'closure_correction_mismatch'))

    def test_scope_mismatch_rejected(self):
        with Listener(self.press_db, 'press') as press, \
                Listener(self.desk_db, 'desk',
                         lesson_scope=(self.old['id'], 'other-ref')) as desk:
            corr = self.register(press)
            status, body = desk.request('POST', '/lesson-corrections/install', corr)
            self.assertEqual((status, body['error']), (409, 'lesson_scope_conflict'))
            status, body = desk.request('POST', '/lesson-reads', {
                'request_id': 'out-of-scope', 'copy_id': self.copies['jia'],
                'reference_id': self.ref})
            self.assertEqual((status, body['error']),
                             (409, 'lesson_read_out_of_scope'))

    def test_press_role_cannot_serve_desk_routes(self):
        with Listener(self.press_db, 'press') as press:
            status, _ = press.request('GET', '/lesson-reads/read-1')
            self.assertEqual(status, 404)
            status, _ = press.request('POST', '/lesson-corrections/install', {})
            self.assertEqual(status, 404)

    def test_reference_presence_and_pending_closure_resubmit(self):
        with Listener(self.press_db, 'press') as press:
            status, body = press.request('POST', '/corrections', {
                'request_id': 'corr-missing-ref', 'old_impression_id': self.old['id'],
                'reference_id': 'nope', 'new_impression_id': self.new['id']})
            self.assertEqual((status, body['error']),
                             (404, 'correction_reference_not_found'))

            draft = self.call(press, 201, 'POST', '/drafts', {
                'paragraphs': [{'id': 'A', 'text': '翻页练习'},
                               {'id': 'Y', 'text': '练习'}],
                'references': []})
            proof = self.call(press, 201, 'POST', '/proofs', {
                'draft_id': draft['id'],
                'pages': [{'slot': '1', 'paragraph_ids': ['A']},
                          {'slot': '2', 'paragraph_ids': ['Y']}]})
            unsigned_new = self.call(press, 201, 'POST', '/impressions',
                                     {'proof_id': proof['id'],
                                      'request_id': 'sign-no-ref'})
            status, body = press.request('POST', '/corrections', {
                'request_id': 'corr-new-no-ref', 'old_impression_id': self.old['id'],
                'reference_id': 'r', 'new_impression_id': unsigned_new['id']})
            self.assertEqual((status, body['error']),
                             (409, 'correction_reference_missing_in_new_edition'))

            corr = self.register(press, request_id='corr-resubmit')
            status, body = press.request('POST', self.close_path(corr['correction_id']), {
                'closure': {'correction_id': corr['correction_id'],
                            'complete': False, 'pending_reads': ['read-9'], 'copies': []}})
            self.assertEqual((status, body['error']),
                             (202, 'closure_still_pending'))
            self.assertEqual(body['pending_reads'], ['read-9'])

            empty_closure = {'correction_id': corr['correction_id'], 'complete': True,
                             'pending_reads': [], 'copies': []}
            closed = self.call(press, 200, 'POST', self.close_path(corr['correction_id']),
                               {'closure': empty_closure})
            self.assertEqual(closed['copies'], [])
            record = self.call(press, 200, 'GET',
                               f"/corrections/{corr['correction_id']}")
            self.assertEqual(record['copies'], [])


class TestCliScope(unittest.TestCase):
    def test_cli_scope_bootstrap_via_serve(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / 'cli.sqlite3'
            with Listener(db, 'desk', lesson_scope=('impression-7', 'r')) as desk:
                status, body = desk.request('GET', '/health')
                self.assertEqual((status, body), (200, {'status': 'ready'}))
                status, body = desk.request('POST', '/lesson-reads', {
                    'request_id': 'x', 'copy_id': 'copy-1', 'reference_id': 'r'})
                self.assertEqual(status, 404)
                self.assertEqual(body['error'], 'copy_not_found')
            with Listener(db, 'desk') as reopened:
                status, body = reopened.request('GET', '/health')
                self.assertEqual(status, 200)


if __name__ == '__main__':
    unittest.main()
