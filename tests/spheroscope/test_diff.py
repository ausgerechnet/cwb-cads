from pandas import DataFrame

from cads.spheroscope.slot_query import (add_slot_marks, categorise_pair,
                                         categorise_spans,
                                         count_slot_categories, diff_matches,
                                         diff_slots, pair_matches, slot_span,
                                         span_mark)


def matches(spans, anchors=None):
    """Synthetic dump: list of (match, matchend), optional list of anchor dicts"""

    rows = list()
    for i, (match, matchend) in enumerate(spans):
        row = {'match': match, 'matchend': matchend, 'context': match - 5, 'contextend': matchend + 5}
        if anchors:
            row.update(anchors[i])
        rows.append(row)

    return DataFrame(rows)


def categories(df_a, df_b, **kwargs):

    df = diff_matches(df_a, df_b, **kwargs)

    return list(zip(df['match'], df['matchend'], df['category']))


def test_categorise_pair():

    def m(match, matchend, anchors={}):
        return {'match': match, 'matchend': matchend, 'anchors': anchors}

    assert categorise_pair(m(10, 15, {'0': 10}), m(10, 15, {'0': 10})) == 'identical'
    assert categorise_pair(m(10, 15, {'0': 10}), m(10, 15, {'0': 11})) == 'anchors'
    assert categorise_pair(m(10, 15), m(10, 16)) == 'near'
    assert categorise_pair(m(10, 15), m(9, 14)) == 'near'
    assert categorise_pair(m(10, 15), m(10, 17)) == 'extended'
    assert categorise_pair(m(10, 15), m(8, 15)) == 'extended'
    assert categorise_pair(m(10, 15), m(10, 12)) == 'reduced'
    assert categorise_pair(m(10, 15), m(13, 20)) == 'shifted'
    assert categorise_pair(m(10, 15), None) == 'only_A'
    assert categorise_pair(None, m(10, 15)) == 'only_B'

    # tolerance
    assert categorise_pair(m(10, 15), m(10, 16), tolerance=0) == 'extended'
    assert categorise_pair(m(10, 15), m(10, 17), tolerance=2) == 'near'


def test_pair_start():

    df_a = matches([(10, 15), (20, 25), (30, 35), (40, 45)])
    df_b = matches([(10, 15), (20, 26), (36, 38), (40, 50), (60, 61)])

    assert sorted(pair_matches(df_a, df_b, 'start'), key=str) == sorted([
        (0, 0), (1, 1), (2, None), (3, 3), (None, 2), (None, 4)
    ], key=str)

    assert sorted(categories(df_a, df_b)) == [
        (10, 15, 'identical'),
        (20, 26, 'near'),
        (30, 35, 'only_A'),
        (36, 38, 'only_B'),
        (40, 50, 'extended'),
        (60, 61, 'only_B'),
    ]


def test_pair_span():

    df_a = matches([(10, 15), (20, 25)])
    df_b = matches([(10, 15), (20, 26)])

    assert sorted(categories(df_a, df_b, same='span')) == [
        (10, 15, 'identical'),
        (20, 25, 'only_A'),
        (20, 26, 'only_B'),
    ]


def test_touching_not_merged():

    # adjacent but disjoint matches stay separate
    df_a = matches([(10, 15)])
    df_b = matches([(16, 20)])

    for same in ['start', 'span', 'overlap']:
        assert sorted(categories(df_a, df_b, same=same)) == [
            (10, 15, 'only_A'),
            (16, 20, 'only_B'),
        ]


def test_pair_overlap():

    df_a = matches([(10, 15), (20, 25), (30, 35), (40, 45)])
    df_b = matches([(9, 12), (13, 22), (31, 34), (40, 42), (50, 55)])

    # A(10, 15) pairs with first overlapping B(9, 12); B(13, 22) then pairs with A(20, 25)
    assert sorted(categories(df_a, df_b, same='overlap')) == [
        (9, 15, 'shifted'),
        (13, 25, 'shifted'),
        (30, 35, 'near'),
        (40, 45, 'reduced'),
        (50, 55, 'only_B'),
    ]


def test_anchors_and_delta():

    df_a = matches([(10, 15), (20, 25)], [{0: 10, 1: 12}, {0: 20, 1: 22}])
    df_b = matches([(10, 15), (20, 25)], [{0: 10, 1: 12}, {0: 20, 1: 23}])

    df = diff_matches(df_a, df_b)
    assert df['category'].to_list() == ['identical', 'anchors']
    assert df['delta'].to_list()[1] == {'match': 0, 'matchend': 0, 'anchors': ['1']}
    assert df['A'].to_list()[1]['anchors'] == {'0': 20, '1': 22}
    assert df['B'].to_list()[1]['anchors'] == {'0': 20, '1': 23}


def test_empty():

    df_a = matches([(10, 15)])
    df_b = DataFrame(columns=['match', 'matchend', 'context', 'contextend'])

    assert categories(df_a, df_b) == [(10, 15, 'only_A')]
    assert categories(df_b, df_b) == []


def test_categorise_spans():

    assert categorise_spans((10, 15), (10, 15)) == 'identical'
    assert categorise_spans((10, 15), (11, 15)) == 'near'
    assert categorise_spans((10, 15), (8, 16)) == 'extended'
    assert categorise_spans((10, 15), (12, 14)) == 'reduced'
    assert categorise_spans((10, 15), (13, 20)) == 'shifted'
    assert categorise_spans((10, 15), (17, 20)) == 'moved'
    # spans that do not overlap but are within the tolerance are near
    assert categorise_spans((10, 10), (11, 11)) == 'near'
    assert categorise_spans((10, 10), (11, 11), tolerance=0) == 'moved'
    # touching is not overlapping
    assert categorise_spans((10, 15), (16, 22)) == 'moved'
    assert categorise_spans((10, 15), (15, 22)) == 'shifted'


def test_slot_span():

    record = {'match': 10, 'matchend': 20, 'anchors': {'0': 12, '1': 15, '2': -1}}

    assert slot_span(record, {'slot': 's', 'start': 'match', 'end': '0'}) == (10, 12)
    assert slot_span(record, {'slot': 's', 'start': '1', 'end': 'matchend'}) == (15, 20)
    # anchor not set
    assert slot_span(record, {'slot': 's', 'start': '2', 'end': 'matchend'}) is None
    # anchor not in query
    assert slot_span(record, {'slot': 's', 'start': '5', 'end': 'matchend'}) is None
    # empty slot (start > end)
    assert slot_span(record, {'slot': 's', 'start': '1', 'end': '0'}) is None


def test_diff_slots_by_name():

    # B renumbers the anchors: slots are compared by name
    slots_a = [{'slot': 'speaker', 'start': 'match', 'end': '0'},
               {'slot': 'content', 'start': '1', 'end': 'matchend'}]
    slots_b = [{'slot': 'content', 'start': '3', 'end': 'matchend'},
               {'slot': 'speaker', 'start': 'match', 'end': '0'},
               {'slot': 'new', 'start': '4', 'end': '4'}]
    a = {'match': 10, 'matchend': 20, 'anchors': {'0': 11, '1': 14}}
    b = {'match': 10, 'matchend': 20, 'anchors': {'0': 11, '3': 15, '4': 18}}

    slots = diff_slots(a, b, slots_a, slots_b)
    assert list(slots) == ['speaker', 'content', 'new']
    assert slots['speaker'] == {'A': [10, 11], 'B': [10, 11], 'category': 'identical'}
    assert slots['content'] == {'A': [14, 20], 'B': [15, 20], 'category': 'near'}
    assert slots['new'] == {'A': None, 'B': [18, 18], 'category': 'only_B'}

    # unpaired lines
    assert diff_slots(a, None, slots_a, slots_b)['content']['category'] == 'only_A'
    assert diff_slots(a, None, slots_a, slots_b)['new']['category'] is None
    assert diff_slots(None, b, slots_a, slots_b)['speaker']['category'] == 'only_B'


def test_diff_matches_slots():

    slots = [{'slot': 'verb', 'start': '0', 'end': '0'},
             {'slot': 'rest', 'start': '1', 'end': 'matchend'}]
    df_a = matches([(10, 15), (20, 25), (30, 35)], [{0: 11, 1: 12}, {0: 21, 1: 22}, {0: 31, 1: 32}])
    df_b = matches([(10, 15), (20, 25), (40, 45)], [{0: 11, 1: 12}, {0: 24, 1: 25}, {0: 41, 1: 42}])

    df = diff_matches(df_a, df_b, slots_a=slots, slots_b=slots)
    assert [s['verb']['category'] for s in df['slots']] == ['identical', 'moved', 'only_A', 'only_B']
    assert [s['rest']['category'] for s in df['slots']] == ['identical', 'reduced', 'only_A', 'only_B']

    counts = count_slot_categories(df, slots, slots)
    assert counts['verb']['moved'] == 1
    assert counts['rest']['reduced'] == 1
    assert sum(counts['verb'].values()) == len(df)

    # without slots
    assert diff_matches(df_a, df_b)['slots'].to_list() == [{}] * 4


def test_span_mark():

    assert span_mark(5, (3, 6), (5, 9)) == 'AB'
    assert span_mark(3, (3, 6), (5, 9)) == 'A'
    assert span_mark(9, (3, 6), (5, 9)) == 'B'
    assert span_mark(10, (3, 6), (5, 9)) == 'O'
    assert span_mark(4, (3, 6), None) == 'A'
    assert span_mark(4, None, None) == 'O'


def test_add_slot_marks():

    def m(match, matchend, anchors):
        return {'match': match, 'matchend': matchend, 'anchors': anchors}

    slots = [{'slot': 'verb', 'start': '0', 'end': '0'}, {'slot': 'rest', 'start': '1', 'end': 'matchend'}]
    a = m(10, 13, {'0': 11, '1': 12})
    b = m(11, 14, {'0': 11, '1': 13})

    tokens = add_slot_marks([{'cpos': c} for c in range(9, 16)], a, b, diff_slots(a, b, slots, slots))
    assert [t['match'] for t in tokens] == ['O', 'A', 'AB', 'AB', 'AB', 'B', 'O']
    assert [t['slot:verb'] for t in tokens] == ['O', 'O', 'AB', 'O', 'O', 'O', 'O']
    assert [t['slot:rest'] for t in tokens] == ['O', 'O', 'O', 'A', 'AB', 'B', 'O']

    # lines found by one query only: tags A / O
    tokens = add_slot_marks([{'cpos': c} for c in range(9, 15)], a, None, diff_slots(a, None, slots, slots))
    assert [t['match'] for t in tokens] == ['O', 'A', 'A', 'A', 'A', 'O']
    assert [t['slot:rest'] for t in tokens] == ['O', 'O', 'O', 'A', 'A', 'O']
