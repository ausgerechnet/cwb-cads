from flask import url_for


def test_anchors_in_macros(client, auth):
    """anchor points set in (nested) macro bodies are returned"""

    auth_header = auth.login()
    with client:
        client.get("/")

        def post_macro(name, body):
            r = client.post(url_for('library.create_macro_endpoint', corpus_id=1, propagate=False),
                            json={'name': name, 'valency': 0, 'body': body}, headers=auth_header)
            assert r.status_code == 201

        def matches(cqp):
            q = client.put(url_for('spheroscope.slot_query.get_or_create'),
                           json={'cqp_query': cqp, 'corpus_id': 1, 'slots': [], 'corrections': []},
                           headers=auth_header)
            assert q.status_code == 200
            m = client.get(url_for('spheroscope.slot_query.matches', id=q.json['id']), headers=auth_header)
            assert m.status_code == 200
            assert len(m.json['matches']) > 0
            return m.json['matches']

        post_macro('anchor_adjn', '@1[pos="ADJA"] @2[pos="NN"]')
        post_macro('anchor_np', '@0[pos="ART"] /anchor_adjn[]')

        # anchors in the macro body (0) and in a nested macro (1, 2)
        for line in matches('/anchor_np[]'):
            assert set(line['anchors']) == {'0', '1', '2'}
            assert line['anchors']['0'] == line['match']
            assert line['anchors']['1'] == line['match'] + 1
            assert line['anchors']['2'] == line['matchend']

        # anchors in the query and in the macro
        for line in matches('/anchor_np[] @3[pos="\\$,"]'):
            assert set(line['anchors']) == {'0', '1', '2', '3'}
            assert line['anchors']['3'] == line['matchend']
