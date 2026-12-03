import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.http_fixture import Listener, issue_payload


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def run_day(assertions, database):
    inputs = json.loads((EXAMPLES / 'workshop-day.json').read_text(encoding='utf-8'))
    expected = json.loads((EXAMPLES / 'workshop-day-expected.json').read_text(encoding='utf-8'))

    def request(client, status, method, path, payload=None):
        actual_status, body = client.request(method, path, payload)
        assertions.assertEqual(actual_status, status, (method, path, body))
        return body

    def publish(client, version):
        draft = request(client, 201, 'POST', '/drafts', version['draft'])
        proof = request(client, 201, 'POST', '/proofs', {'draft_id': draft['id'], 'pages': version['pages']})
        impression = request(client, 201, 'POST', '/impressions',
                             {'proof_id': proof['id'], 'request_id': version['print_request']})
        assertions.assertTrue(impression['preflight']['ok'])
        assertions.assertEqual(impression['edition']['pages'], proof['pages'])
        assertions.assertEqual(impression['edition']['references'], proof['references'])
        return proof, impression

    def read(client, issued, impression):
        copy_url = f"/copies/{issued['copy_id']}"
        copy = request(client, 200, 'GET', copy_url)
        result = request(client, 200, 'GET', f'{copy_url}/references/r')
        assertions.assertEqual(copy['receipt'], issued['receipt'])
        assertions.assertEqual(copy['pages'], impression['edition']['pages'])
        assertions.assertEqual(copy['references'], impression['edition']['references'])
        for field in ('source_origin', 'target_origin'):
            assertions.assertEqual(result[field]['impression_id'], impression['id'])
            assertions.assertEqual(result[field]['proof_id'], impression['edition']['proof_id'])
            assertions.assertEqual(result[field]['draft_id'], impression['edition']['draft_id'])
        return {'target_id': result['target_id'], 'target': result['target'],
                'text': result['target_paragraph']['text']}

    with Listener(database, 'press') as press, Listener(database, 'desk') as desk:
        old_proof, old_impression = publish(press, inputs['old'])
        old_payload = issue_payload(old_impression['id'], 'morning-issue', 'morning-reader')
        old_issue = request(desk, 200, 'POST', '/issues', old_payload)
        assertions.assertEqual(request(desk, 200, 'POST', '/issues', old_payload), old_issue)
        read(desk, old_issue, old_impression)
        new_proof, new_impression = publish(press, inputs['new'])
        assertions.assertNotEqual(old_impression['id'], new_impression['id'])
        print_url = f"/impressions/{old_impression['id']}"
        assertions.assertEqual(request(press, 200, 'GET', print_url), old_impression)
        press.stop()
        new_payload = issue_payload(new_impression['id'], 'evening-issue', 'evening-reader')
        new_issue = request(desk, 200, 'POST', '/issues', new_payload)
        downstream = {'old': read(desk, old_issue, old_impression), 'new': read(desk, new_issue, new_impression)}

    def observe(proof):
        return {'markers': {page['slot']: {p['id']: p['marker'] for p in page['paragraphs']}
                            for page in proof['pages']}, 'references': proof['references']}

    actual = {'old': observe(old_proof), 'new': observe(new_proof)}
    assertions.assertEqual(actual, expected['proofs'])
    assertions.assertEqual(downstream, expected['reading'])
    return {
        'case_id': 'old_read', 'input': inputs,
        'expected': expected['proofs'], 'actual': actual,
        'downstream_expected': expected['reading'], 'downstream_actual': downstream,
        'code_paths': ['layout/placement.py', 'layout/markers.py', 'layout/reference_projection.py',
                       'press/preflight.py', 'press/reference_audit.py', 'desk/issue.py',
                       'reading/reference_lookup.py'],
        'oracle': '手算每一页按交稿顺序从 1 编号。旧 A 的指引在旧册第 2 页标记 1 读到 X，新 A 的同位置指引在新版读到 Y。两册各自核对签印出处。',
    }


class TestWorkshopDay(unittest.TestCase):
    def test_workshop_day(self):
        with TemporaryDirectory() as directory:
            run_day(self, Path(directory) / 'day.sqlite3')


def main():
    with TemporaryDirectory() as directory:
        observed = run_day(unittest.TestCase(), Path(directory) / 'demo.sqlite3')
    print('POINTWISE_SCENARIO ' + json.dumps(observed, ensure_ascii=False))


if __name__ == '__main__':
    main()
