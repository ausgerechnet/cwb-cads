"""Acceptance test for issue 17: re-running a whole development session (as in
the case-study notebooks) executes no CQP query and creates no new library
versions or slot queries.

"""
from uuid import uuid4

from ccc.cqp import CQP
from flask import url_for


def test_replay_session_runs_no_cqp(client, auth, monkeypatch):

    auth_header = auth.login()
    with client:
        client.get("/")

        # count CQP queries actually executed (i.e. not answered from a cache)
        executed = list()
        nqr_from_query = CQP.nqr_from_query

        def counting_nqr_from_query(self, query, *args, **kwargs):
            executed.append(query)
            return nqr_from_query(self, query, *args, **kwargs)

        monkeypatch.setattr(CQP, 'nqr_from_query', counting_nqr_from_query)

        # the ccc cache outlives the database: make the content new in every test run
        run = f"never-{uuid4().hex}"

        def post(endpoint, **json):
            r = client.post(url_for(endpoint, corpus_id=1), json=json, headers=auth_header)
            assert r.status_code in (200, 201), r.json
            return r.json

        def get(endpoint, **params):
            r = client.get(url_for(endpoint, **params), headers=auth_header)
            assert r.status_code == 200, r.json
            return r.json

        def slot_query(cqp):
            r = client.put(url_for('spheroscope.slot_query.get_or_create'),
                           json={'cqp_query': cqp, 'corpus_id': 1, 'slots': [], 'corrections': []},
                           headers=auth_header)
            assert r.status_code == 200
            return r.json['id']

        def history(name, query_id):
            h = client.post(url_for('spheroscope.query_history.create'), json={'name': name},
                            headers=auth_header).json['id']
            client.put(url_for('spheroscope.query_history.add_query', id=h),
                       json={'query_id': query_id, 'comment': 'manual'}, headers=auth_header)
            return h

        def newest(h):
            return get('spheroscope.query_history.get_history', id=h)['entries'][-1]['query']['id']

        def look_at(h):
            """what a user does after each step: matches, concordance, diff to previous entry"""
            ids = [e['query']['id'] for e in get('spheroscope.query_history.get_history', id=h)['entries']]
            m = get('spheroscope.slot_query.matches', id=ids[-1])
            get('spheroscope.slot_query.concordance', id=ids[-1])
            if len(ids) > 1 and ids[-2] != ids[-1]:
                get('spheroscope.slot_query.diff', id1=ids[-2], id2=ids[-1])
            return len(m['matches'])

        def state():
            wordlists = get('library.get_word_lists', corpus_id=1)
            macros = get('library.get_macros', corpus_id=1)
            queries = get('spheroscope.slot_query.get_all', corpus_id=1)
            return (sorted((w['name'], w['version']) for w in wordlists if w['name'].startswith('replay_')),
                    sorted((m['name'], m['version']) for m in macros if m['name'].startswith('replay_')),
                    sorted(q['id'] for q in queries))

        def session(suffix):
            """replays a development session; returns the number of matches after each step"""

            nr = list()

            # 1. draft library (uploaded as macro file), queries and histories
            post('library.import_definitions',
                 wordlists=[{'name': 'replay_verbs', 'words': ['sagen', 'geben', run]}],
                 macros=("MACRO replay_verb(0) [lemma = $replay_verbs] ;\n"
                         "MACRO replay_vg(0) /replay_verb[] [pos = \"ART\"] ;\n"))
            h_main = history(f'main-{suffix}', slot_query('/replay_vg[] [pos = "NN"]'))
            h_zero = history(f'zero-{suffix}', slot_query(f'/replay_vg[] [lemma = "{run}"]'))
            nr += [look_at(h_main), look_at(h_zero)]

            # 2. bug fix in a macro (propagated to replay_vg and both queries)
            post('library.create_macro_endpoint', name='replay_verb', valency=0,
                 body='[lemma = $replay_verbs & pos = "VVFIN"]')
            nr += [look_at(h_main), look_at(h_zero)]

            # 3. new word list version
            post('library.create_word_list', name='replay_verbs', words=['sagen', run])
            nr += [look_at(h_main), look_at(h_zero)]

            # 4. rollback of the word list
            post('library.create_word_list', name='replay_verbs', words=['sagen', 'geben', run])
            nr += [look_at(h_main), look_at(h_zero)]

            return nr, newest(h_main), newest(h_zero)

        # first run: executes CQP
        executed.clear()
        nr_1, main_1, zero_1 = session('1')
        assert len(executed) > 0
        assert nr_1[0] > nr_1[4] > 0              # fewer verbs, fewer matches
        assert nr_1[0] >= nr_1[2]                 # fix restricts the macro
        assert nr_1[6] == nr_1[2]                 # rollback
        assert all(n == 0 for n in nr_1[1::2])    # zero-match history
        state_1 = state()

        # second run (same database, no reset): no CQP query, no new objects, same results
        executed.clear()
        nr_2, main_2, zero_2 = session('2')
        assert executed == []
        assert nr_2 == nr_1
        assert (main_2, zero_2) == (main_1, zero_1)
        assert state() == state_1
