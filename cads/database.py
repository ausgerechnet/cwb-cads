#!/usr/bin/python3
# -*- coding: utf-8 -*-

import hashlib
import json
import os
import re
from collections import namedtuple
from datetime import datetime, timezone

from ccc import Corpus as Crps
from flask import Blueprint, current_app
from flask_login import UserMixin
from numpy import log
from pandas import DataFrame
from sqlalchemy import text
from werkzeug.security import generate_password_hash

from . import db
from .utils import AMS_DICT

bp = Blueprint('database', __name__, url_prefix='/database', cli_group='database')


def get_or_create(model, **kwargs):
    """
    """

    instance = model.query.filter_by(**kwargs).first()

    if not instance:
        instance = model(**kwargs)
        db.session.add(instance)
        db.session.commit()

    return instance


def init_db():
    """clear the existing data and create new tables"""

    db.drop_all()
    db.create_all()

    # roles
    admin_role = Role(name='admin', description='admin stuff')
    db.session.add(admin_role)
    read_role = Role(name='read-only', description='only GET requests')
    db.session.add(read_role)
    db.session.commit()

    # users
    admin = User(username='admin',
                 password_hash=generate_password_hash(current_app.config['ADMIN_PASSWORD']),
                 first_name='Admin',
                 last_name='Istrinator',
                 email='admin@istrination.com')
    admin.roles.append(admin_role)
    db.session.add(admin)
    db.session.commit()


users_roles = db.Table(
    'users_roles',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
    db.Column('role_id', db.Integer, db.ForeignKey('role.id'))
)

subcorpus_segmentation_span = db.Table(
    'sub_corpus_segmentation_span',
    db.Column('subcorpus_id', db.Integer, db.ForeignKey('sub_corpus.id', ondelete='CASCADE')),
    db.Column('segmentation_span_id', db.Integer, db.ForeignKey('segmentation_span.id', ondelete='CASCADE'))
)

collection_subcorpus = db.Table(
    'collection_subcorpus',
    db.Column('collection_id', db.Integer, db.ForeignKey('sub_corpus_collection.id')),
    db.Column('subcorpus_id', db.Integer, db.ForeignKey('sub_corpus.id'))
)


# USERS #
#########
class User(db.Model, UserMixin):
    """User

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    created = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    first_name = db.Column(db.Unicode(255), nullable=False, server_default=u'')
    last_name = db.Column(db.Unicode(255), nullable=False, server_default=u'')
    username = db.Column(db.Unicode(255), nullable=False, server_default=u'', unique=True)
    email = db.Column(db.Unicode(255), nullable=False, server_default=u'', unique=True)
    email_confirmed_at = db.Column(db.DateTime)

    password_hash = db.Column(db.Unicode(255), nullable=False, server_default='')
    reset_password_token = db.Column(db.Unicode(255), nullable=False, server_default=u'')

    active = db.Column('is_active', db.Boolean(), nullable=False, server_default='0')
    roles = db.relationship('Role', secondary=users_roles)

    discoursemes = db.relationship('Discourseme', backref='user')
    constellations = db.relationship('Constellation', backref='user')
    # collocations = db.relationship('Collocation', backref='user')
    # keywords = db.relationship('Keyword', backref='user')


class Role(db.Model):
    """Role

    """

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Unicode(255), nullable=False, server_default=u'', unique=True)  # for @roles_accepted()
    description = db.Column(db.Unicode(255), server_default=u'')


# CORPORA #
###########
class Corpus(db.Model):
    """Corpus

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.Unicode)
    language = db.Column(db.Unicode)
    register = db.Column(db.Unicode)
    description = db.Column(db.Unicode)

    cwb_id = db.Column(db.Unicode)
    embeddings = db.Column(db.Unicode)  # TODO → attributes

    attributes = db.relationship('CorpusAttributes', backref='corpus', passive_deletes=True, cascade='all, delete')
    segmentations = db.relationship('Segmentation', backref='corpus', passive_deletes=True, cascade='all, delete')
    subcorpora = db.relationship('SubCorpus', backref='corpus', passive_deletes=True, cascade='all, delete')
    collections = db.relationship('SubCorpusCollection', backref='corpus', passive_deletes=True, cascade='all, delete')
    queries = db.relationship('Query', backref='corpus', passive_deletes=True, cascade='all, delete')

    _nr_tokens = db.Column(db.Integer)

    @property
    def s_default(self):
        """default s-attribute to link matches to contexts"""
        from .corpus import sort_s
        return sort_s(self.s_atts)[0]

    @property
    def p_default(self):
        """default p-attribute for discourseme descriptions ("analyses")"""
        from .corpus import sort_p
        return sort_p(self.p_atts)[0]

    @property
    def p_atts(self):
        return [att.level for att in self.attributes if att.attribute == 'p_atts']

    @property
    def s_atts(self):
        return [att.level for att in self.attributes if att.attribute == 's_atts']

    @property
    def s_annotations(self):
        return [att.level for att in self.attributes if att.attribute == 's_annotations']

    @property
    def nr_tokens(self):
        if not self._nr_tokens:
            self._nr_tokens = int(self.ccc().size())
            db.session.commit()
        return self._nr_tokens

    def get_s_att(self, level, key):
        att = None
        for s in self.segmentations:
            if s.level == level:
                for ann in s.annotations:
                    if ann.key == key:
                        att = ann
        return att

    def ccc(self):
        return Crps(corpus_name=self.cwb_id,
                    lib_dir=os.path.join(current_app.config['CCC_LIB_DIR'], f"corpus_{self.id}"),
                    cqp_bin=current_app.config['CCC_CQP_BIN'],
                    registry_dir=current_app.config['CCC_REGISTRY_DIR'],
                    data_dir=current_app.config['CCC_DATA_DIR'],
                    inval_cache=False)


class CorpusAttributes(db.Model):
    """Corpus Attributes

    """
    id = db.Column(db.Integer, primary_key=True)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id', ondelete='CASCADE'), index=True)
    attribute = db.Column(db.Unicode)  # p(ositional) or s(tructural)
    level = db.Column(db.Unicode)  # word, lemma, ... text, p, s, ...
    embeddings = db.Column(db.Integer, db.ForeignKey('embeddings.id'))  # only for p-attributes


class SubCorpus(db.Model):
    """SubCorpus

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id', ondelete='CASCADE'), index=True)
    segmentation_id = db.Column(db.Integer, db.ForeignKey('segmentation.id', ondelete='CASCADE'), index=True)

    name = db.Column(db.Unicode)
    description = db.Column(db.Unicode)

    nqr_cqp = db.Column(db.Unicode)

    spans = db.relationship('SegmentationSpan', secondary=subcorpus_segmentation_span, backref=db.backref('sub_corpus'), passive_deletes=True)
    queries = db.relationship('Query', backref='subcorpus', passive_deletes=True, cascade='all, delete')
    collections = db.relationship('SubCorpusCollection', backref='subcorpus', passive_deletes=True, cascade='all, delete')

    _nr_tokens = db.Column(db.Integer)

    @property
    def nr_tokens(self):
        if not self._nr_tokens:
            self._nr_tokens = int(self.ccc().size())
            db.session.commit()
        return self._nr_tokens

    def ccc(self):
        crps = self.corpus.ccc()
        if self.nqr_cqp is None:
            current_app.logger.debug('subcorpus :: creating NQR')
            df = DataFrame([vars(s) for s in self.spans], columns=['match', 'matchend']).sort_values(by='match')
            subcrps = crps.subcorpus(subcorpus_name=None, df_dump=df, overwrite=True)
            self.nqr_cqp = subcrps.subcorpus_name
            db.session.commit()
        else:
            subcrps = crps.subcorpus(subcorpus_name=self.nqr_cqp)
        return subcrps

    @property
    def segmentation(self):
        return self.spans[0].segmentation


class SubCorpusCollection(db.Model):
    """Collection of subcorpora (of one corpus). Created from DateTime variable.

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Unicode)
    description = db.Column(db.Unicode)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id', ondelete='CASCADE'), index=True)
    subcorpus_id = db.Column(db.Integer, db.ForeignKey('sub_corpus.id', ondelete='CASCADE'), index=True)

    level = db.Column(db.Unicode)
    key = db.Column(db.Unicode)
    time_interval = db.Column(db.Unicode)
    subcorpora = db.relationship("SubCorpus", secondary=collection_subcorpus)


class Embeddings(db.Model):
    """Embeddings

    """
    id = db.Column(db.Integer, primary_key=True)
    path = db.Column(db.Unicode)
    name = db.Column(db.Unicode)
    description = db.Column(db.Unicode)
    language = db.Column(db.Unicode)
    register = db.Column(db.Unicode)


class Segmentation(db.Model):
    """Corpus segmentation / annotation layers

    """

    id = db.Column(db.Integer, primary_key=True)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id', ondelete='CASCADE'))
    level = db.Column(db.Unicode)  # collection, text, p, s, ...
    spans = db.relationship('SegmentationSpan', backref='segmentation', passive_deletes=True, cascade='all, delete')
    annotations = db.relationship('SegmentationAnnotation', backref='segmentation', passive_deletes=True, cascade='all, delete')


class SegmentationAnnotation(db.Model):
    """

    """

    id = db.Column(db.Integer, primary_key=True)
    segmentation_id = db.Column(db.Integer, db.ForeignKey('segmentation.id', ondelete='CASCADE'), index=True)
    key = db.Column(db.Unicode)
    value_type = db.Column(db.Unicode)  # boolean, unicode, datetime, numeric
    segmentation_span_annotation = db.relationship('SegmentationSpanAnnotation', backref='segmentation_annotation',
                                                   passive_deletes=True, cascade='all, delete')


class SegmentationSpan(db.Model):
    """

    """

    id = db.Column(db.Integer, primary_key=True)
    segmentation_id = db.Column(db.Integer, db.ForeignKey('segmentation.id', ondelete='CASCADE'), index=True)
    match = db.Column(db.Integer)
    matchend = db.Column(db.Integer)
    segmentation_span_annotation = db.relationship('SegmentationSpanAnnotation', backref='segmentation_span', passive_deletes=True, cascade='all, delete')


class SegmentationSpanAnnotation(db.Model):
    """Segmentation annotation (= meta data)

    """

    id = db.Column(db.Integer, primary_key=True)
    segmentation_annotation_id = db.Column(db.Integer, db.ForeignKey('segmentation_annotation.id', ondelete='CASCADE'), index=True)
    segmentation_span_id = db.Column(db.Integer, db.ForeignKey('segmentation_span.id', ondelete='CASCADE'), index=True)
    value_boolean = db.Column(db.Boolean)
    value_unicode = db.Column(db.Unicode)
    value_datetime = db.Column(db.DateTime)
    value_numeric = db.Column(db.Numeric)


# QUERIES #
###########
MacroCallSpan = namedtuple('MacroCallSpan', ['start', 'end', 'name', 'arguments'])

macro_call_start = re.compile(r"/([a-zA-Z_][a-zA-Z0-9_\-]*)\[")


def skip_string(text, i):
    """Returns the position after the quoted string starting at text[i]"""

    quote = text[i]
    i += 1
    while i < len(text):
        if text[i] == '\\':
            i += 2
            continue
        if text[i] == quote:
            return i + 1
        i += 1

    return len(text)


def parse_macro_call_arguments(text, i):
    """Parses the arguments of a macro call starting at text[i] (after the opening bracket).
    Arguments are separated by commas outside quotes; the call ends at the first ']' outside quotes.

    Returns the list of (stripped) arguments and the position after the closing bracket,
    or (None, None) if the call is not terminated.
    """

    arguments = list()
    start = i
    while i < len(text):
        c = text[i]
        if c in '"\'':
            i = skip_string(text, i)
            continue
        if c == ',':
            arguments.append(text[start:i].strip())
            start = i + 1
        elif c == ']':
            last = text[start:i].strip()
            if arguments or last:
                arguments.append(last)
            return arguments, i + 1
        i += 1

    return None, None


def parse_macro_calls(text):
    """Finds all macro calls /name[arg, ...] in a query or macro body (outside quoted strings),
    parsing arguments the way CQP does: quotes protect ',' and ']'.

    Returns a list of MacroCallSpan(start, end, name, arguments); valency = len(arguments).
    """

    calls = list()
    i = 0
    while i < len(text):
        c = text[i]
        if c in '"\'':
            i = skip_string(text, i)
            continue
        if c == '/':
            match = macro_call_start.match(text, i)
            if match:
                arguments, end = parse_macro_call_arguments(text, match.end())
                if arguments is not None:
                    calls.append(MacroCallSpan(i, end, match[1], arguments))
                    i = end
                    continue
        i += 1

    return calls


def mangle_wordlist_call(text, wl, identifier=None):
    """Replaces calls of word list wl.name with its versioned identifier (or the given one)"""

    identifier = f"{wl.name}__v{wl.version}" if identifier is None else identifier

    # do not touch longer identifiers sharing this prefix
    pattern = fr"\${re.escape(wl.name)}(?![a-zA-Z0-9_\-])"

    return re.sub(pattern, lambda m: f"${identifier}", text, flags=re.S)


def mangle_macro_call(text, macro, identifier=None):
    """Replaces calls of macro.name with macro.valency arguments with its versioned identifier (or the given one)"""

    identifier = macro.canonical_name if identifier is None else identifier

    for call in reversed(parse_macro_calls(text)):
        if call.name == macro.name and len(call.arguments) == macro.valency:
            text = text[:call.start] + "/" + identifier + text[call.start + 1 + len(call.name):]

    return text


def fingerprint(*parts):
    """Hash of JSON-serialisable parts (identifies library content independently of versions)"""

    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:16]


def current_wordlist(corpus_id, name):
    """Returns the current version of a word list (or None): the one activated last"""

    return WordList.query \
        .filter(WordList.corpus_id == corpus_id) \
        .filter(WordList.name == name) \
        .order_by(WordList.activated.desc(), WordList.version.desc()) \
        .first()


def current_macro(corpus_id, name, valency):
    """Returns the current version of a macro (or None): the one activated last"""

    return Macro.query \
        .filter(Macro.corpus_id == corpus_id) \
        .filter(Macro.name == name) \
        .filter(Macro.valency == valency) \
        .order_by(Macro.activated.desc(), Macro.version.desc()) \
        .first()


def resolve_macro_body(body, corpus_id):
    """Resolves word list and macro calls in a macro body to the current
    versions in the library and mangles their identifiers.

    Returns the mangled body, the resolved word lists, and the resolved
    macros. Raises ValueError if a dependency is undefined.
    Nothing is added to the session.
    """

    wordlists = list()
    macros = list()

    # nested word lists
    nested_wordlists = {m[1] for m in re.finditer(r"\$([a-zA-Z_][a-zA-Z0-9_\-]*)", body)}
    if nested_wordlists:
        current_app.logger.debug(f"\tcontains nested word list calls: '{nested_wordlists}'")

    for identifier in nested_wordlists:
        wl = current_wordlist(corpus_id, identifier)

        if not wl:
            raise ValueError(f"undefined word list {identifier}")

        body = mangle_wordlist_call(body, wl)
        wordlists.append(wl)

    # nested macros
    nested_macros = {(call.name, len(call.arguments)) for call in parse_macro_calls(body)}
    if nested_macros:
        current_app.logger.debug(f"\tcontains nested macro calls: '{nested_macros}'")

    for identifier, valency in nested_macros:
        nm = current_macro(corpus_id, identifier, valency)

        if not nm:
            raise ValueError(f"undefined nested macro call {identifier} with valency {valency}")

        body = mangle_macro_call(body, nm)
        macros.append(nm)

    return body, wordlists, macros


def dependencies_up_to_date(dependencies):
    """Checks whether all (nested) dependencies are the current versions"""

    for wl in dependencies['wordlists']:
        if wl['version'] != wl['current_version']:
            return False
    for macro in dependencies['macros']:
        if macro['version'] != macro['current_version'] or not dependencies_up_to_date(macro):
            return False

    return True


ANCHOR_PATTERN = re.compile(r"@(\d)")


def find_anchors(text):
    """Anchor points (0–9) set in a CQP query or macro body"""

    return {int(a) for a in ANCHOR_PATTERN.findall(text or "")}


def macro_anchors(macro, seen=None):
    """Anchor points set in a macro body, including nested macros (recursively)"""

    seen = set() if seen is None else seen
    if macro.id in seen:
        return set()
    seen.add(macro.id)

    anchors = find_anchors(macro.body)
    for nm in macro.nested_macro:
        anchors |= macro_anchors(nm.nested, seen)

    return anchors


class Query(db.Model):
    """Query: executed in CQP and dumped to disk

    """

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.Unicode(255))
    version = db.Column(db.Unicode(255))
    type = db.Column(db.Unicode(10))
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    description = db.Column(db.Unicode)

    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id', ondelete='CASCADE'))
    subcorpus_id = db.Column(db.Integer, db.ForeignKey('sub_corpus.id', ondelete='CASCADE'))  # run on previously defined subcorpus
    zero_matches = db.Column(db.Boolean, default=False)
    error = db.Column(db.Boolean, default=False)

    comment = db.Column(db.Unicode)

    filter_sequence = db.Column(db.Unicode)

    match_strategy = db.Column(db.Unicode, default='longest')
    cqp_query = db.Column(db.Unicode)
    s = db.Column(db.Unicode)   # should be segmentation_id

    nqr_cqp = db.Column(db.Unicode)  # resulting NQR in CWB
    random_seed = db.Column(db.Integer, default=42)  # for concordancing

    matches = db.relationship('Matches', backref='_query', passive_deletes=True, cascade='all, delete')
    breakdowns = db.relationship('Breakdown', backref='_query', passive_deletes=True, cascade='all, delete')
    collocations = db.relationship('Collocation', backref='_query', passive_deletes=True, cascade='all, delete')
    concordances = db.relationship('Concordance', backref='_query', passive_deletes=True, cascade='all, delete')
    cotexts = db.relationship('Cotext', backref='_query', passive_deletes=True, cascade='all, delete')

    wordlist_calls = db.relationship("WordListCall", passive_deletes=True, cascade='all, delete')
    macro_calls = db.relationship("MacroCall", passive_deletes=True, cascade='all, delete')

    __table_args__ = (
        db.UniqueConstraint("name", "version"),  # alternative primary key for version history
        {'sqlite_autoincrement': True}           # never reuse ids of deleted queries
    )

    __mapper_args__ = {
        "polymorphic_on": "type",
        "polymorphic_identity": "query",
    }

    def __init__(self, library_from=None, **kwargs):
        """Adds the query and its library calls to the session (flushes, but does not commit).
        Raises ValueError (before anything is added) if library calls cannot be resolved."""

        super(Query, self).__init__(**kwargs)

        if library_from is not None:
            # use the library versions of another query (e.g. for filtered copies)
            wordlists = [call.wordlist for call in library_from.wordlist_calls]
            macros = [call.macro for call in library_from.macro_calls]
        else:
            # resolve library calls to the current versions
            _, wordlists, macros = resolve_macro_body(self.cqp_query, self.corpus_id)

        db.session.add(self)
        db.session.flush()

        # save relationships for later mangling before execution
        for wl in wordlists:
            db.session.add(WordListCall(query_id=self.id, wordlist_id=wl.id))
        for macro in macros:
            db.session.add(MacroCall(query_id=self.id, macro_id=macro.id))
        db.session.flush()

    @property
    def dependencies(self):
        """Library versions used by this query (recursively)"""
        return {
            'wordlists': [call.wordlist.dependency() for call in self.wordlist_calls],
            'macros': [call.macro.dependency() for call in self.macro_calls]
        }

    @property
    def up_to_date(self):
        """Whether all library versions used by this query (recursively) are the current ones"""
        return dependencies_up_to_date(self.dependencies)

    @property
    def mangled_query(self):
        """Preprocessed version of cqp_query with mangled identifiers.
        When the query string contains references to macros or word lists from the library,
        this is the only canonically executable version of the query.
        TODO: deprecate unmangled, direct access to `self.cqp_query`, make this the default
        """

        # process query to mangle library identifiers
        mangled_query = self.cqp_query

        for mc in self.macro_calls:
            mangled_query = mangle_macro_call(mangled_query, mc.macro)

        for wlc in self.wordlist_calls:
            mangled_query = mangle_wordlist_call(mangled_query, wlc.wordlist)

        return mangled_query

    @property
    def content_query(self):
        """Version of cqp_query with library identifiers replaced by content identifiers
        (see WordList.content_name, Macro.content_name): queries with the same content
        query expand to the same CQP query, whatever versions they use. Used for
        execution, so that cached results (by query string) are reused when the same
        library content is posted again as a new version (e.g. on rollback), and are
        never reused for different content. Requires write_content_library()."""

        content_query = self.cqp_query

        for mc in self.macro_calls:
            content_query = mangle_macro_call(content_query, mc.macro, mc.macro.content_name)

        for wlc in self.wordlist_calls:
            content_query = mangle_wordlist_call(content_query, wlc.wordlist, wlc.wordlist.content_name)

        return content_query

    @property
    def anchors(self):
        """Anchor points set in the query, including the bodies of (nested) macros.
        ccc only sees the query string, so these have to be passed explicitly."""

        anchors = find_anchors(self.cqp_query)
        seen = set()
        for mc in self.macro_calls:
            anchors |= macro_anchors(mc.macro, seen)

        return sorted(anchors)

    @property
    def known_zero_matches(self):
        """Whether this query, or another one with the same content query, context break,
        matching strategy and subcorpus, was executed without matches (ccc does not cache
        empty results)"""

        if self.zero_matches:
            return True

        content_query = self.content_query
        candidates = Query.query.filter(
            Query.id != self.id,
            Query.zero_matches.is_(True),
            Query.corpus_id == self.corpus_id,
            Query.subcorpus_id == self.subcorpus_id,     # IS NULL for None
            Query.cqp_query == self.cqp_query,
            Query.s == self.s,
            Query.match_strategy == self.match_strategy
        )

        return any(candidate.content_query == content_query for candidate in candidates)

    def write_content_library(self):
        """Writes the word lists and macros used by this query (recursively) to the library
        directory under their content identifiers, so that content_query can be executed"""

        for mc in self.macro_calls:
            mc.macro.write_content()

        for wlc in self.wordlist_calls:
            wlc.wordlist.write_content()

    @property
    def number_matches(self):
        sql_query = f"SELECT count(*) FROM matches WHERE query_id == {self.id};"
        con = db.session.connection()
        result = con.execute(text(sql_query))
        return result.first()[0]

    @property
    def corpus_name(self):
        return self.corpus.name

    def get_breakdown(self, p):

        breakdowns = [b for b in self.breakdowns if b.p == p]

        if len(breakdowns) == 0:
            from .breakdown import ccc_breakdown
            current_app.logger.debug("no breakdown found, creating")
            breakdown = get_or_create(Breakdown, query_id=self.id, p=p)
            ccc_breakdown(breakdown)
            return breakdown
        elif len(breakdowns) == 1:
            current_app.logger.debug("found exactly one breakdown")
            return breakdowns[0]
        else:
            current_app.logger.warning("no unique breakdown found, returning last")
            return breakdowns[-1]


class Matches(db.Model):
    """Matches

    """

    id = db.Column(db.Integer, primary_key=True)
    query_id = db.Column(db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'), index=True)

    contextid = db.Column(db.Integer, index=True)  # should be segmentation_span_id
    match = db.Column(db.Integer, nullable=False, index=True)
    matchend = db.Column(db.Integer, nullable=False, index=True)


# BREAKDOWN #
#############
class Breakdown(db.Model):
    """Breakdown

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    query_id = db.Column(db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'), index=True)

    p = db.Column(db.Unicode, nullable=False)

    items = db.relationship('BreakdownItems', backref='breakdown', passive_deletes=True, cascade='all, delete')

    _nr_tokens = None

    @property
    def nr_tokens(self):
        if self._nr_tokens is None:
            self._nr_tokens = self._query.subcorpus.nr_tokens if self._query.subcorpus else self._query.corpus.nr_tokens
        return self._nr_tokens


class BreakdownItems(db.Model):
    """Breakdown Items

    """

    __table_args__ = (db.UniqueConstraint('breakdown_id', 'item'), {'sqlite_autoincrement': True})

    id = db.Column(db.Integer, primary_key=True)

    breakdown_id = db.Column(db.Integer, db.ForeignKey('breakdown.id', ondelete='CASCADE'), index=True)

    item = db.Column(db.Unicode)
    freq = db.Column(db.Integer)

    @property
    def nr_tokens(self):
        return self.breakdown.nr_tokens

    @property
    def ipm(self):
        return self.freq / self.nr_tokens * 10**6


# CONCORDANCE #
###############
class Concordance(db.Model):
    """Concordance

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)

    query_id = db.Column(db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'), index=True)

    sort_by = db.Column(db.String)
    sort_offset = db.Column(db.Integer)
    random_seed = db.Column(db.Integer)

    lines = db.relationship('ConcordanceLines', backref='concordance', passive_deletes=True, cascade='all, delete')


class ConcordanceLines(db.Model):
    """Concordance Lines

    """

    id = db.Column(db.Integer, primary_key=True)

    concordance_id = db.Column(db.Integer, db.ForeignKey('concordance.id', ondelete='CASCADE'), index=True)

    match = db.Column(db.Integer, index=True)  # , db.ForeignKey('matches.id', ondelete='CASCADE'))
    contextid = db.Column(db.Integer)


# COTEXT #
##########
class Cotext(db.Model):
    """Cotext

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    query_id = db.Column(db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'), index=True)

    context = db.Column(db.Integer)  # max. offset / window
    context_break = db.Column(db.String)  # s-attribute

    lines = db.relationship('CotextLines', backref='cotext', passive_deletes=True, cascade='all, delete')


class CotextLines(db.Model):
    """Cotext Lines

    """

    id = db.Column(db.Integer, primary_key=True)

    cotext_id = db.Column(db.Integer, db.ForeignKey('cotext.id', ondelete='CASCADE'), index=True)

    match_pos = db.Column(db.Integer, index=True)  # should link to matches
    cpos = db.Column(db.Integer, index=True)
    offset = db.Column(db.Integer)


# SEMANTIC MAPS #
#################
class SemanticMap(db.Model):
    """Semantic Map

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    name = db.Column(db.Unicode)

    embeddings = db.Column(db.Unicode)  # db.Column(db.Integer, db.ForeignKey('embeddings.id'))
    method = db.Column(db.Unicode)  # db.Column(Enum('tsne', 'umap', name='method_enum'))

    collocations = db.relationship('Collocation', backref='semantic_map', passive_deletes=True, cascade='all, delete')
    keywords = db.relationship('Keyword', backref='semantic_map', passive_deletes=True, cascade='all, delete')

    coordinates = db.relationship('Coordinates', backref='semantic_map', passive_deletes=True, cascade='all, delete')


class Coordinates(db.Model):
    """Coordinates

    """

    __table_args__ = (db.UniqueConstraint('semantic_map_id', 'item'), {'sqlite_autoincrement': True})

    id = db.Column(db.Integer(), primary_key=True)
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    semantic_map_id = db.Column(db.Integer, db.ForeignKey('semantic_map.id', ondelete='CASCADE'))

    item = db.Column(db.Unicode, nullable=False)
    x = db.Column(db.Float, nullable=False)
    y = db.Column(db.Float, nullable=False)
    x_user = db.Column(db.Float)
    y_user = db.Column(db.Float)


# COLLOCATION #
###############
class Collocation(db.Model):
    """Collocation Analysis

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    p = db.Column(db.Unicode(255), nullable=False)
    s_break = db.Column(db.Unicode(255), nullable=True)
    window = db.Column(db.Integer, nullable=True)
    marginals = db.Column(db.Unicode, nullable=False)

    query_id = db.Column(db.Integer, db.ForeignKey('query.id', ondelete='CASCADE'))

    semantic_map_id = db.Column(db.Integer, db.ForeignKey('semantic_map.id', ondelete='CASCADE'))

    items = db.relationship('CollocationItem', backref='collocation', passive_deletes=True, cascade='all, delete')

    measure_ranges = dict()

    @property
    def nr_items(self):
        sql_query = f"SELECT count(*) FROM collocation_item WHERE collocation_id == {self.id};"
        con = db.session.connection()
        result = con.execute(text(sql_query))
        return result.first()[0]

    @property
    def corpus(self):
        return self._query.corpus

    def get_measure_range(self, measure):

        if measure not in self.measure_ranges.keys():
            items = CollocationItemScore.query.filter_by(collocation_id=self.id, measure=measure)
            measure_min = items.order_by(CollocationItemScore.score).first().score
            measure_max = items.order_by(CollocationItemScore.score.desc()).first().score
            self.measure_ranges.update({measure: {'min': measure_min, 'max': measure_max}})

        return self.measure_ranges[measure]

    def top_items(self, per_am=200):
        """Return top items of collocation analysis.

        Breakdown of nodes is included separately but excluded from the 200 per AM.

        """
        from .utils import AMS_DICT

        focus_items = self._query.get_breakdown(self.p).items
        focus_items_surface = [i.item for i in focus_items]
        focus_items_collocation_item_ids = [i.id for i in self.items if i.item in focus_items_surface]

        collocation_item_ids = set()
        for am in AMS_DICT.keys():
            scores = CollocationItemScore.query.filter(
                CollocationItemScore.collocation_id == self.id,
                CollocationItemScore.measure == am,
                ~ CollocationItemScore.collocation_item_id.in_(focus_items_collocation_item_ids)
            ).order_by(CollocationItemScore.score.desc()).paginate(page=1, per_page=per_am)
            disc_items_ids = {s.collocation_item_id for s in scores}
            collocation_item_ids.update(disc_items_ids)

        collocation_items = CollocationItem.query.filter(CollocationItem.id.in_(collocation_item_ids))
        top_items = [item.item for item in collocation_items if ((item.f / item.f1) > ((item.f2 - item.f) / (item.N - item.f1)))]
        top_items.extend([i.item for i in focus_items])

        return top_items


class CollocationItem(db.Model):
    """Per-item frequency counts for collocation analyses.

    """

    id = db.Column(db.Integer, primary_key=True)

    collocation_id = db.Column(db.Integer, db.ForeignKey('collocation.id', ondelete='CASCADE'), index=True)

    item = db.Column(db.Unicode)

    f = db.Column(db.Integer)
    f1 = db.Column(db.Integer)
    f2 = db.Column(db.Integer)
    N = db.Column(db.Integer)

    scores = db.relationship("CollocationItemScore", backref='collocation_item', passive_deletes=True, cascade='all, delete')

    @property
    def raw_scores(self):

        O11 = self.f
        O12 = self.f1 - O11
        O21 = self.f2 - O11
        O22 = self.N - O11 - O12 - O21
        R1 = O11 + O12
        R2 = O21 + O22
        C1 = O11 + O21
        C2 = O12 + O22
        N = R1 + R2

        return [
            {'measure': 'O11', 'score': O11},
            {'measure': 'O12', 'score': O12},
            {'measure': 'O21', 'score': O21},
            {'measure': 'O22', 'score': O22},
            {'measure': 'R1', 'score': R1},
            {'measure': 'R2', 'score': R2},
            {'measure': 'C1', 'score': C1},
            {'measure': 'C2', 'score': C2},
            {'measure': 'N', 'score': N}
        ]

    def scale_measure(self, measure='conservative_log_ratio'):

        measure_max = self.collocation.get_measure_range(measure)['max']
        measure = [s.score for s in self.scores if s.measure == measure][0]

        if measure_max == 0:
            return measure

        if measure == 'log_likelihood':
            return log(measure) / log(measure_max)

        return measure / measure_max

    @property
    def scaled_scores(self):

        return [
            {'measure': measure, 'score': self.scale_measure(measure)} for measure in AMS_DICT.keys()
        ]


class CollocationItemScore(db.Model):
    """Per-item and per-measure scores for collocation analyses.

    """
    id = db.Column(db.Integer, primary_key=True)

    collocation_id = db.Column(db.Integer, db.ForeignKey('collocation.id', ondelete='CASCADE'), index=True)
    collocation_item_id = db.Column(db.Integer, db.ForeignKey('collocation_item.id', ondelete='CASCADE'), index=True)

    measure = db.Column(db.Unicode)
    score = db.Column(db.Float)


# KEYWORD #
###########
class Keyword(db.Model):
    """Keyword Analysis

    """

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer(), db.ForeignKey('user.id', ondelete='CASCADE'))
    modified = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    corpus_id = db.Column(db.Integer(), db.ForeignKey('corpus.id', ondelete='CASCADE'), nullable=False)
    subcorpus_id = db.Column(db.Integer(), db.ForeignKey('sub_corpus.id', ondelete='CASCADE'), nullable=True)
    p = db.Column(db.Unicode(255), nullable=False)  # TODO

    corpus_id_reference = db.Column(db.Integer(), db.ForeignKey('corpus.id', ondelete='CASCADE'), nullable=False)
    subcorpus_id_reference = db.Column(db.Integer(), db.ForeignKey('sub_corpus.id', ondelete='CASCADE'), nullable=True)
    p_reference = db.Column(db.Unicode(255), nullable=False)  # TODO

    semantic_map_id = db.Column(db.Integer, db.ForeignKey('semantic_map.id', ondelete='CASCADE'))

    sub_vs_rest = db.Column(db.Boolean)
    min_freq = db.Column(db.Integer)

    items = db.relationship('KeywordItem', backref='keyword', passive_deletes=True, cascade='all, delete')

    measure_ranges = dict()     # will be populated by get_measure_range

    @property
    def nr_items(self):
        sql_query = f"SELECT count(*) FROM keyword_item WHERE keyword_id == {self.id};"
        con = db.session.connection()
        result = con.execute(text(sql_query))
        return result.first()[0]

    @property
    def corpus(self):
        return db.get_or_404(Corpus, self.corpus_id)

    @property
    def corpus_name(self):
        return self.corpus.name

    @property
    def subcorpus(self):
        return db.get_or_404(SubCorpus, self.subcorpus_id) if self.subcorpus_id else None

    @property
    def subcorpus_name(self):
        return self.subcorpus.name if self.subcorpus else None

    @property
    def corpus_reference(self):
        return db.get_or_404(Corpus, self.corpus_id_reference)

    @property
    def corpus_name_reference(self):
        return self.corpus_reference.name

    @property
    def subcorpus_reference(self):
        return db.get_or_404(SubCorpus, self.subcorpus_id_reference) if self.subcorpus_id_reference else None

    @property
    def subcorpus_name_reference(self):
        return self.subcorpus_reference.name if self.subcorpus_reference else None

    @property
    def N1(self):
        return self.items[0].N1

    @property
    def N2(self):
        return self.items[0].N2

    def get_measure_range(self, measure):

        if measure not in self.measure_ranges.keys():
            items = KeywordItemScore.query.filter_by(keyword_id=self.id, measure=measure)
            measure_min = items.order_by(KeywordItemScore.score).first().score
            measure_max = items.order_by(KeywordItemScore.score.desc()).first().score
            self.measure_ranges.update({measure: {'min': measure_min, 'max': measure_max}})

        return self.measure_ranges[measure]

    def top_items(self, per_am=200):
        """Return top items of keyword analysis.

        """
        from .utils import AMS_DICT
        keyword_item_ids = set()
        for measure in AMS_DICT.keys():
            items = KeywordItemScore.query.filter_by(keyword_id=self.id, measure=measure)
            scores = items.order_by(KeywordItemScore.score.desc()).paginate(page=1, per_page=per_am)
            keyword_item_ids.update({s.keyword_item_id for s in scores})
        keyword_items = KeywordItem.query.filter(KeywordItem.id.in_(keyword_item_ids))
        return [item.item for item in keyword_items if ((item.f1 / item.N1) > (item.f2/item.N2))]

    def sub_vs_rest_strategy(self):
        """map (sub-)corpora to target and reference, and check whether to apply sub-vs-rest correction

        """

        if self.subcorpus_id:
            corpus = self.subcorpus
            target_is_subcorpus = True
        else:
            corpus = self.corpus
            target_is_subcorpus = False

        if self.subcorpus_id_reference:
            corpus_reference = self.subcorpus_reference
            reference_is_subcorpus = True
        else:
            corpus_reference = self.corpus_reference
            reference_is_subcorpus = False

        sub_vs_rest = False
        if self.sub_vs_rest and (target_is_subcorpus ^ reference_is_subcorpus):  # xor
            if target_is_subcorpus:
                if corpus.corpus.id == corpus_reference.id:
                    sub_vs_rest = True
            if reference_is_subcorpus:
                if corpus_reference.corpus.id == corpus.id:
                    sub_vs_rest = True

        if self.sub_vs_rest and target_is_subcorpus and reference_is_subcorpus:
            current_app.logger.warning("forcing sub-vs-rest correction without checking if there's is actual overlap")
            sub_vs_rest = True

        return {
            'sub_vs_rest': sub_vs_rest,
            'target': corpus,
            'target_is_subcorpus': target_is_subcorpus,
            'reference': corpus_reference,
            'reference_is_subcorpus': reference_is_subcorpus
        }


class KeywordItem(db.Model):
    """Per-item frequency counts for keyword analyses.

    """

    id = db.Column(db.Integer, primary_key=True)

    keyword_id = db.Column(db.Integer, db.ForeignKey('keyword.id', ondelete='CASCADE'), index=True)

    item = db.Column(db.Unicode)

    f1 = db.Column(db.Integer)
    N1 = db.Column(db.Integer)
    f2 = db.Column(db.Integer)
    N2 = db.Column(db.Integer)

    scores = db.relationship("KeywordItemScore", backref='keyword_item', passive_deletes=True, cascade='all, delete')

    @property
    def raw_scores(self):

        O11 = self.f1
        O12 = self.N1 - O11
        O21 = self.f2
        O22 = self.N2 - O21
        R1 = O11 + O12
        R2 = O21 + O22
        C1 = O11 + O21
        C2 = O12 + O22
        N = R1 + R2

        return [
            {'measure': 'O11', 'score': O11},
            {'measure': 'O12', 'score': O12},
            {'measure': 'O21', 'score': O21},
            {'measure': 'O22', 'score': O22},
            {'measure': 'R1', 'score': R1},
            {'measure': 'R2', 'score': R2},
            {'measure': 'C1', 'score': C1},
            {'measure': 'C2', 'score': C2},
            {'measure': 'N', 'score': N}
        ]

    def scale_measure(self, measure='conservative_log_ratio'):

        measure_max = self.keyword.get_measure_range(measure)['max']
        measure = [s.score for s in self.scores if s.measure == measure][0]

        if measure_max == 0:
            return measure

        if measure == 'log_likelihood':
            import numpy as np
            return np.log(measure) / np.log(measure_max)

        return measure / measure_max

    @property
    def scaled_scores(self):

        return [
            {'measure': measure, 'score': self.scale_measure(measure)} for measure in [
                'O11', 'E11', 'ipm', 'ipm_reference', 'ipm_expected',
                'conservative_log_ratio',
                'log_likelihood',
                'dice',
                'log_ratio',
                'mutual_information'
            ]
        ]


class KeywordItemScore(db.Model):
    """Per-item and per-measure scores for keyword analyses.

    """
    id = db.Column(db.Integer, primary_key=True)

    keyword_id = db.Column(db.Integer, db.ForeignKey('keyword.id', ondelete='CASCADE'), index=True)
    keyword_item_id = db.Column(db.Integer, db.ForeignKey('keyword_item.id', ondelete='CASCADE'), index=True)

    measure = db.Column(db.Unicode)
    score = db.Column(db.Float)


# WORD LISTS AND MACROS #
#########################
class WordList(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.Unicode(255), nullable=False)
    version = db.Column(db.Integer, nullable=False)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id'), nullable=False)
    # user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

    modified = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    # the current version of a word list is the one activated last (see activate)
    activated = db.Column(db.Integer, nullable=False, default=0)

    words = db.relationship("WordListWords", backref="word_list", cascade="all, delete", order_by="WordListWords.id")
    # p_att = db.Column(db.Unicode(50), nullable=False)

    comment = db.Column(db.Unicode)

    __table_args__ = (
        db.UniqueConstraint("name", "version", "corpus_id"),  # alternative primary key for version history
        {'sqlite_autoincrement': True}
    )

    @property
    def word_list(self):
        return [w.word for w in self.words]

    @property
    def latest_version(self):
        return db.session.query(db.func.max(WordList.version)) \
            .filter(WordList.corpus_id == self.corpus_id, WordList.name == self.name) \
            .scalar()

    @property
    def current_version(self):
        return current_wordlist(self.corpus_id, self.name).version

    @property
    def current(self):
        return self.version == self.current_version

    def activate(self):
        """Makes this version the current one (flushes)"""
        self.activated = (db.session.query(db.func.max(WordList.activated))
                          .filter(WordList.corpus_id == self.corpus_id, WordList.name == self.name)
                          .scalar() or 0) + 1
        db.session.add(self)
        db.session.flush()

    def dependency(self):
        return {'id': self.id, 'name': self.name, 'version': self.version,
                'latest_version': self.latest_version, 'current_version': self.current_version}

    @property
    def content_name(self):
        """Identifier of the content (set of words), independent of the version"""
        return f"{self.name}__h{fingerprint(sorted(set(self.word_list)))}"

    @property
    def path(self):
        return os.path.join(current_app.config['CCC_LIB_DIR'], f"corpus_{self.corpus_id}", "wordlists", f"{self.name}__v{self.version}.txt")

    def write(self, path=None):
        path = self.path if path is None else path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wt") as f:
            f.write("\n".join(self.word_list))

    def write_content(self):
        """Writes the word list under its content identifier (unless it exists)"""
        path = os.path.join(os.path.dirname(self.path), self.content_name + ".txt")
        if not os.path.exists(path):
            self.write(path)


class WordListWords(db.Model):

    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer(), primary_key=True)
    wordlist_id = db.Column(db.Integer, db.ForeignKey('word_list.id', ondelete='CASCADE'))

    word = db.Column(db.Unicode(), nullable=True)

    def __str__(self):
        return self.word


class WordListCall(db.Model):

    __table_args__ = {'sqlite_autoincrement': True}

    query_id = db.Column(db.Integer, db.ForeignKey("query.id", ondelete="CASCADE"), primary_key=True)
    wordlist_id = db.Column(db.Integer, db.ForeignKey('word_list.id', ondelete="CASCADE"), primary_key=True)

    wordlist = db.relationship("WordList")


class Macro(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.Unicode(255), nullable=False)
    valency = db.Column(db.Integer, nullable=False)
    argument_names = db.Column(db.Unicode(255), nullable=True)
    version = db.Column(db.Integer, nullable=False)
    corpus_id = db.Column(db.Integer, db.ForeignKey('corpus.id'), nullable=False)
    # user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

    modified = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    # the current version of a macro is the one activated last (see activate)
    activated = db.Column(db.Integer, nullable=False, default=0)

    body = db.Column(db.Unicode)

    comment = db.Column(db.Unicode)

    nested_wordlist = db.relationship("NestedWordList", passive_deletes=True, cascade='all, delete')
    nested_macro = db.relationship("NestedMacro", passive_deletes=True,
                                   cascade='all, delete', primaryjoin="Macro.id == NestedMacro.macro_id")

    __table_args__ = (
        db.UniqueConstraint("name", "valency", "version", "corpus_id"),  # alternative primary key for version history
        {'sqlite_autoincrement': True}
    )

    def __init__(self, **kwargs):
        # resolve dependencies first so that init fails before anything is added to the session
        body, wordlists, macros = resolve_macro_body(kwargs['body'], kwargs['corpus_id'])
        kwargs['body'] = body

        super(Macro, self).__init__(**kwargs)
        db.session.add(self)
        db.session.flush()

        # save dependencies in the db
        for wl in wordlists:
            db.session.add(NestedWordList(macro_id=self.id, wordlist_id=wl.id))
        for nm in macros:
            db.session.add(NestedMacro(macro_id=self.id, nested_id=nm.id))

    @property
    def argument_list(self):
        return json.loads(self.argument_names) if self.argument_names else None

    @property
    def definition(self):
        """Body with versioned identifiers of nested word lists and macros replaced by their names,
        i.e. the body as it can be posted again"""

        body = self.body
        for nested in self.nested_macro:
            macro = nested.nested
            body = body.replace(f"/{macro.canonical_name}[", f"/{macro.name}[")
        for nested in self.nested_wordlist:
            wl = nested.wordlist
            body = re.sub(fr"\${re.escape(wl.name)}__v{wl.version}(?![a-zA-Z0-9_\-])", lambda m: f"${wl.name}", body)

        return body

    @property
    def content_body(self):
        """Body with versioned identifiers of nested word lists and macros replaced by their content identifiers"""

        body = self.body
        for nested in self.nested_macro:
            macro = nested.nested
            body = body.replace(f"/{macro.canonical_name}[", f"/{macro.content_name}[")
        for nested in self.nested_wordlist:
            wl = nested.wordlist
            body = re.sub(fr"\${re.escape(wl.name)}__v{wl.version}(?![a-zA-Z0-9_\-])",
                          lambda m: f"${wl.content_name}", body)

        return body

    @property
    def content_name(self):
        """Identifier of the content (valency, argument names, body with content identifiers
        of nested word lists and macros), independent of the version"""
        return f"{self.name}__{self.valency}__h{fingerprint(self.valency, self.argument_names, self.content_body)}"

    @property
    def latest_version(self):
        return db.session.query(db.func.max(Macro.version)) \
            .filter(Macro.corpus_id == self.corpus_id, Macro.name == self.name, Macro.valency == self.valency) \
            .scalar()

    @property
    def dependencies(self):
        """Library versions used by this macro (recursively)"""
        return {
            'wordlists': [nested.wordlist.dependency() for nested in self.nested_wordlist],
            'macros': [nested.nested.dependency() for nested in self.nested_macro]
        }

    @property
    def up_to_date(self):
        """Whether all library versions used by this macro (recursively) are the current ones"""
        return dependencies_up_to_date(self.dependencies)

    @property
    def current_version(self):
        return current_macro(self.corpus_id, self.name, self.valency).version

    @property
    def current(self):
        return self.version == self.current_version

    def activate(self):
        """Makes this version the current one (flushes)"""
        self.activated = (db.session.query(db.func.max(Macro.activated))
                          .filter(Macro.corpus_id == self.corpus_id, Macro.name == self.name,
                                  Macro.valency == self.valency)
                          .scalar() or 0) + 1
        db.session.add(self)
        db.session.flush()

    def dependency(self):
        return {
            'id': self.id, 'name': self.name, 'valency': self.valency,
            'version': self.version, 'latest_version': self.latest_version,
            'current_version': self.current_version,
            **self.dependencies
        }

    @property
    def canonical_name(self):
        return f"{self.name}__{self.valency}__v{self.version}"

    @property
    def path(self):
        return os.path.join(current_app.config['CCC_LIB_DIR'], f"corpus_{self.corpus_id}",
                            "macros", self.canonical_name + ".txt")

    def write(self, name=None, body=None):
        name = self.canonical_name if name is None else name
        body = self.body if body is None else body
        path = os.path.join(os.path.dirname(self.path), name + ".txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wt") as f:

            if self.argument_names:
                names = json.loads(self.argument_names)
                assert len(names) == self.valency
                argstring = " ".join(f"${i}={n}" for i, n in enumerate(names))
                f.write(f"MACRO {name}({argstring})\n")
            else:
                f.write(f"MACRO {name}({self.valency})\n")
            f.write(body)
            f.write(";\n")

    def write_content(self):
        """Writes the macro and its nested word lists and macros (recursively)
        under their content identifiers (unless they exist)"""

        for nested in self.nested_macro:
            nested.nested.write_content()
        for nested in self.nested_wordlist:
            nested.wordlist.write_content()

        name = self.content_name
        if not os.path.exists(os.path.join(os.path.dirname(self.path), name + ".txt")):
            self.write(name, self.content_body)


class NestedMacro(db.Model):

    __table_args__ = {'sqlite_autoincrement': True}

    macro_id = db.Column(db.Integer, db.ForeignKey('macro.id', ondelete="CASCADE"), primary_key=True)
    nested_id = db.Column(db.Integer, db.ForeignKey('macro.id', ondelete="CASCADE"), primary_key=True)

    nested = db.relationship("Macro", foreign_keys=[nested_id], viewonly=True)


class NestedWordList(db.Model):

    __table_args__ = {'sqlite_autoincrement': True}

    macro_id = db.Column(db.Integer, db.ForeignKey('macro.id', ondelete="CASCADE"), primary_key=True)
    wordlist_id = db.Column(db.Integer, db.ForeignKey('word_list.id', ondelete="CASCADE"), primary_key=True)

    wordlist = db.relationship("WordList", viewonly=True)


class MacroCall(db.Model):

    __table_args__ = {'sqlite_autoincrement': True}

    query_id = db.Column(db.Integer, db.ForeignKey("query.id", ondelete="CASCADE"), primary_key=True)
    macro_id = db.Column(db.Integer, db.ForeignKey('macro.id', ondelete="CASCADE"), primary_key=True)

    macro = db.relationship("Macro")


# CLI #
#######
@bp.cli.command('init')
def init_db_cmd():

    init_db()
