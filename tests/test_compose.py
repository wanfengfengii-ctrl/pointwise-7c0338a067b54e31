from tests.http_fixture import FIRST_DRAFT, FIRST_PAGES, WorkshopCase


class TestCompose(WorkshopCase):
    def test_cross_page_projection(self):
        proof = self.proof()
        self.assertEqual(proof['references'], [
            {'id': 'r', 'source_id': 'A', 'target_id': 'X',
             'source': {'slot': '1', 'marker': 1}, 'target': {'slot': '2', 'marker': 1}},
        ])
        self.assertEqual(proof['pages'][1]['paragraphs'], [{'id': 'X', 'text': '原练习', 'marker': 1}])

    def test_unknown_target(self):
        saved = self.expect(201, 'POST', '/drafts', FIRST_DRAFT)
        bad = {**FIRST_DRAFT, 'references': [{'id': 'r', 'source': 'A', 'target': 'missing'}]}
        result = self.expect(422, 'POST', '/drafts', bad)
        self.assertEqual(result['error'], 'unknown_reference_endpoint')
        proof = self.expect(201, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': FIRST_PAGES})
        self.assertEqual(proof['references'][0]['target_id'], 'X')
        self.assertEqual(self.counts('drafts'), (1,))

    def test_prior_revision_target(self):
        saved = self.expect(201, 'POST', '/drafts', FIRST_DRAFT)
        only_a = {**FIRST_DRAFT, 'paragraphs': FIRST_DRAFT['paragraphs'][:1]}
        self.expect(422, 'POST', '/drafts', only_a)
        proof = self.expect(201, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': FIRST_PAGES})
        self.assertEqual(proof['references'][0]['target'], {'slot': '2', 'marker': 1})
        self.assertEqual(self.counts('drafts'), (1,))

    def test_duplicate_id(self):
        saved = self.expect(201, 'POST', '/drafts', FIRST_DRAFT)
        duplicate = {**FIRST_DRAFT, 'paragraphs': [*FIRST_DRAFT['paragraphs'], {'id': 'X', 'text': '副文'}]}
        result = self.expect(422, 'POST', '/drafts', duplicate)
        self.assertEqual(result['error'], 'duplicate_paragraph_id')
        proof = self.expect(201, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': FIRST_PAGES})
        self.assertEqual(proof['pages'][1]['paragraphs'][0]['text'], '原练习')
        self.assertEqual(self.counts('drafts'), (1,))

    def test_duplicate_and_missing_placement(self):
        saved = self.expect(201, 'POST', '/drafts', {**FIRST_DRAFT, 'references': []})
        invalid_plans = [
            [{'slot': '1', 'paragraph_ids': ['A', 'A']}],
            [{'slot': '1', 'paragraph_ids': ['A']}],
            [{'slot': '1', 'paragraph_ids': ['A', 'outside']}],
            [{'slot': '1', 'paragraph_ids': ['A']}, {'slot': '1', 'paragraph_ids': ['X']}],
        ]
        for plan in invalid_plans:
            with self.subTest(plan=plan):
                self.expect(422, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': plan})
                self.assertEqual(self.counts('proofs', 'impressions'), (0, 0))
        self.expect(201, 'POST', '/proofs', {'draft_id': saved['id'], 'pages': FIRST_PAGES})

    def test_page_markers(self):
        draft = {**FIRST_DRAFT, 'paragraphs': [*FIRST_DRAFT['paragraphs'], {'id': 'Y', 'text': '补充练习'}]}
        saved = self.expect(201, 'POST', '/drafts', draft)
        pages = [FIRST_PAGES[0], {'slot': '2', 'paragraph_ids': ['Y', 'X']}, {'slot': '3', 'paragraph_ids': []}]
        payload = {'draft_id': saved['id'], 'pages': pages}
        proof = self.expect(201, 'POST', '/proofs', payload)
        expected = [('1', [('A', 1)]), ('2', [('X', 1), ('Y', 2)]), ('3', [])]
        self.assertEqual([(page['slot'], [(p['id'], p['marker']) for p in page['paragraphs']])
                          for page in proof['pages']], expected)
        self.assertEqual(proof['references'][0]['target'], {'slot': '2', 'marker': 1})
        self.assertEqual(proof['references'][0]['target_id'], 'X')
        for order in (['Y', 'X'], ['X', 'Y']):
            equivalent = [pages[0], {'slot': '2', 'paragraph_ids': order}, pages[2]]
            again = self.expect(201, 'POST', '/proofs', {**payload, 'pages': equivalent})
            self.assertEqual((again['pages'], again['references']), (proof['pages'], proof['references']))

    def test_reference_fanout(self):
        draft = {
            'paragraphs': [*FIRST_DRAFT['paragraphs'], {'id': 'Y', 'text': '另一练习'}],
            'references': [*FIRST_DRAFT['references'], {'id': 's', 'source': 'A', 'target': 'Y'}],
        }
        proof = self.proof(draft, [*FIRST_PAGES, {'slot': '3', 'paragraph_ids': ['Y']}])
        self.assertEqual(proof['references'], [
            {'id': 'r', 'source_id': 'A', 'target_id': 'X',
             'source': {'slot': '1', 'marker': 1}, 'target': {'slot': '2', 'marker': 1}},
            {'id': 's', 'source_id': 'A', 'target_id': 'Y',
             'source': {'slot': '1', 'marker': 1}, 'target': {'slot': '3', 'marker': 1}},
        ])
