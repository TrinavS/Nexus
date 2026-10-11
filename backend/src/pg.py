"""PostgreSQL (Supabase) behind the interface the rest of the backend already uses from sqlite3.

The application was written against sqlite3: `db.execute(sql, params)`, `?` placeholders, rows readable by name or index,
`cursor.lastrowid`, `db.commit()`, `db.in_transaction`. Rather than rewrite ~700 queries, `PgConnection` offers that same
surface and translates the few SQLite-only constructs on the way through (see `translate`). Anything that cannot be
translated mechanically is fixed in the query itself.

Transactions follow sqlite3's rules: reading never opens one, the first INSERT/UPDATE/DELETE does, and `commit()` ends it.
"""
import hashlib
import re
import threading
from decimal import Decimal

import psycopg
from psycopg import errors as pgerrors
from psycopg.adapt import Loader

IntegrityError = pgerrors.IntegrityError
LOCK_KEY = 7420001        # serialises writers that need SQLite's `BEGIN IMMEDIATE` guarantee (the audit chain, stock moves)


class _NumericAsFloat(Loader):
    """SUM/AVG over integers come back as NUMERIC; the application (and JSON) expects plain numbers."""

    def load(self, data):
        return float(data)


psycopg.adapters.register_loader("numeric", _NumericAsFloat)


class Row:
    """A result row readable like sqlite3.Row: by position, by column name, unpackable, `dict(row)`-able.

    Deliberately NOT a tuple subclass: the application tells Flask responses (tuples) from database rows with isinstance checks,
    and a sqlite3.Row is never a tuple."""

    __slots__ = ("_values", "_names")

    def __init__(self, values, names):
        self._values, self._names = tuple(values), names

    def __getitem__(self, key):
        if isinstance(key, str):
            try:
                return self._values[self._names.index(key)]
            except ValueError:
                raise IndexError("No item with that key") from None
        return self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __eq__(self, other):
        return self._values == (other._values if isinstance(other, Row) else tuple(other) if isinstance(other, (tuple, list)) else other)

    def __hash__(self):
        return hash(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._names, self._values))})"

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    names = [c.name for c in (cursor.description or [])]

    def make(values):
        return Row(values, names)
    return make


# --- SQL translation ----------------------------------------------------------------------------

_STRING = re.compile(r"('(?:[^']|'')*')")
_INSERT = re.compile(r"^\s*INSERT\s+(OR\s+IGNORE\s+)?INTO\s+(\w+)", re.I)
_DML = re.compile(r"^\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.I)
_NOCASE_EQ = re.compile(r"([\w.]+)\s*=\s*\?\s+COLLATE\s+NOCASE", re.I)
_NOCASE_TERM = re.compile(r"([\w.]+)\s+COLLATE\s+NOCASE", re.I)


def _code(sql, fn):
    """Apply `fn` to the parts of the statement that are not string literals."""
    parts = _STRING.split(sql)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))


def _wrap_boolean_sums(code):
    """SQLite sums comparisons (SUM(status = 'x')); PostgreSQL needs them as 0/1."""
    out, i = [], 0
    for m in re.finditer(r"\bSUM\s*\(", code, re.I):
        if m.start() < i:
            continue
        depth, j = 1, m.end()
        while j < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[j], 0)
            j += 1
        inner = code[m.end():j - 1]
        flat = re.sub(r"\([^()]*\)", "", inner)          # ignore comparisons nested inside function calls / sub-expressions
        if not re.search(r"\bCASE\b", inner, re.I) and re.search(r"(<=|>=|!=|<>|=|<|>|\bIN\b|\bIS\b|\bLIKE\b)", re.sub(r"\bIN\s*\(", "IN ", flat, flags=re.I) if "IN (" in inner.upper() else flat, re.I):
            out.append((m.end(), j - 1, inner))
        i = j
    for start, end, inner in reversed(out):
        code = code[:start] + f"CASE WHEN {inner} THEN 1 ELSE 0 END" + code[end:]
    return code


def translate(sql, with_params=True):
    """SQLite dialect -> PostgreSQL, for one statement. String literals are set aside first so nothing inside them is touched."""
    ignore = bool(re.match(r"^\s*INSERT\s+OR\s+IGNORE\b", sql, re.I))
    literals = []
    sql = re.sub(r"datetime\('now',\s*(?:'localtime',\s*)?'([+-]?\d+) (day|hour|minute)s?'\)",
                 lambda m: f"to_char(now() + interval '{m.group(1)} {m.group(2)}', 'YYYY-MM-DD HH24:MI:SS')", sql, flags=re.I)

    def stash(m):
        literals.append(m.group(0))
        return f"\x00{len(literals) - 1}\x00"

    code = re.sub(r"'(?:[^']|'')*'", stash, sql)
    code = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", code, flags=re.I)
    code = _NOCASE_EQ.sub(r"LOWER(\1) = LOWER(?)", code)
    code = _NOCASE_TERM.sub(r"LOWER(\1)", code)
    code = re.sub(r"\bLIKE\b", "ILIKE", code, flags=re.I)                 # SQLite's LIKE ignores case; PostgreSQL's does not
    code = re.sub(r"last_insert_rowid\(\)", "lastval()", code, flags=re.I)
    code = _wrap_boolean_sums(code)
    # PostgreSQL folds unquoted names to lower case, SQLite keeps them: `AS updatedAt` must stay `updatedAt` in the result.
    code = re.sub(r"\bAS\s+([A-Za-z_]\w*)", lambda m: f'AS "{m.group(1)}"' if re.search(r"[a-z]", m.group(1)) and re.search(r"[A-Z]", m.group(1)) else m.group(0), code, flags=re.I)
    if with_params:
        code = code.replace("%", "%%").replace("?", "%s")
    out = re.sub(r"\x00(\d+)\x00", lambda m: literals[int(m.group(1))].replace("%", "%%") if with_params else literals[int(m.group(1))], code)
    if ignore:
        out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    return out


# --- schema translation -------------------------------------------------------------------------

_TRIGGER = re.compile(r"CREATE TRIGGER IF NOT EXISTS .*?END;", re.S | re.I)

COMPAT_DDL = """
CREATE OR REPLACE FUNCTION round(double precision, integer) RETURNS double precision
    AS 'SELECT round($1::numeric, $2)::double precision' LANGUAGE SQL IMMUTABLE;

CREATE OR REPLACE FUNCTION nexus_audit_guard() RETURNS trigger AS $f$
DECLARE last_hash text; last_id bigint;
BEGIN
    IF TG_OP = 'UPDATE' THEN RAISE EXCEPTION 'audit_log is append-only' USING ERRCODE = '23000'; END IF;
    IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'audit_log is append-only' USING ERRCODE = '23000'; END IF;
    SELECT event_hash, id INTO last_hash, last_id FROM audit_log ORDER BY id DESC LIMIT 1;
    IF NEW.event_hash = '' OR length(NEW.event_hash) <> 64
       OR NEW.previous_hash <> COALESCE(last_hash, '')
       OR NEW.id <> COALESCE(last_id + 1, 1) THEN
        RAISE EXCEPTION 'audit_log insert must extend the event hash chain' USING ERRCODE = '23000';
    END IF;
    RETURN NEW;
END $f$ LANGUAGE plpgsql;
"""

AUDIT_TRIGGERS = """
DROP TRIGGER IF EXISTS audit_no_update ON audit_log;
DROP TRIGGER IF EXISTS audit_no_delete ON audit_log;
DROP TRIGGER IF EXISTS audit_validate_insert ON audit_log;
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log FOR EACH ROW EXECUTE FUNCTION nexus_audit_guard();
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION nexus_audit_guard();
CREATE TRIGGER audit_validate_insert BEFORE INSERT ON audit_log FOR EACH ROW EXECUTE FUNCTION nexus_audit_guard();
"""


def translate_schema(script):
    """The SQLite schema script as PostgreSQL DDL."""
    extra = []
    has_audit = "CREATE TRIGGER IF NOT EXISTS audit_validate_insert" in script
    script = _TRIGGER.sub("", script)

    def table(match):
        name, body = match.group(1), match.group(2)
        # `name TEXT NOT NULL UNIQUE COLLATE NOCASE`  ->  a plain column plus a unique index on LOWER(name)
        for col in re.findall(r"^\s*(\w+)\s+TEXT NOT NULL UNIQUE COLLATE NOCASE", body, re.M):
            body = re.sub(rf"(^\s*{col}\s+TEXT NOT NULL) UNIQUE COLLATE NOCASE", r"\1", body, flags=re.M)
            extra.append(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{name}_{col}_ci ON {name} (LOWER({col}));")
        for cols in re.findall(r"^\s*UNIQUE \(([^)]*COLLATE NOCASE[^)]*)\),?\s*$", body, re.M):
            parts = [re.sub(r"\s+COLLATE NOCASE", "", c.strip()) for c in cols.split(",")]
            exprs = ", ".join(f"LOWER({c.split()[0]})" if "COLLATE" in cols.split(",")[i] else c for i, c in enumerate(parts))
            extra.append(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_{name}_ci ON {name} ({exprs});")
            body = re.sub(r",?\s*\n\s*UNIQUE \([^)]*COLLATE NOCASE[^)]*\),?[ \t]*(?=\n|$)", "", body)
        return f"CREATE TABLE IF NOT EXISTS {name} ({body}\n);"

    script = re.sub(r"CREATE TABLE IF NOT EXISTS (\w+)\s*\((.*?)\n\);", table, script, flags=re.S)
    script = re.sub(r"(\bid\s+)INTEGER(\s+PRIMARY KEY)(\s+AUTOINCREMENT)?", r"\1INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", script)
    script = re.sub(r"\bREAL\b", "DOUBLE PRECISION", script)
    script = re.sub(r"\bAUTOINCREMENT\b", "", script)
    script = re.sub(r"\((\w+) COLLATE NOCASE\)", r"(LOWER(\1))", script)          # CREATE INDEX ... ON contacts(company COLLATE NOCASE)
    script = script.replace("%", "%%") if False else script
    return COMPAT_DDL + script + "\n".join(extra) + ("\n" + AUDIT_TRIGGERS if has_audit else "")


# --- cursors and connections ----------------------------------------------------------------------

class Cursor:
    """What `execute` returns: iterable, `fetchone/fetchall`, `rowcount`, `lastrowid`."""

    def __init__(self, cur, lastrowid=None, rows=None):
        self._cur, self._rows, self.lastrowid = cur, rows, lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount if self._cur is not None else len(self._rows or [])

    def fetchone(self):
        if self._rows is not None:
            return self._rows.pop(0) if self._rows else None
        return self._cur.fetchone() if self._cur.description else None

    def fetchall(self):
        if self._rows is not None:
            rows, self._rows = self._rows, []
            return rows
        return self._cur.fetchall() if self._cur.description else []

    def __iter__(self):
        return iter(self.fetchall())


class PgConnection:
    """A psycopg connection that behaves like the sqlite3 connection the application expects."""

    row_factory = None   # accepted and ignored: rows are always `Row`

    def __init__(self, raw, schema=None, release=None):
        self._raw, self._tx, self._release, self._id_tables = raw, False, release, None
        self.schema = schema

    # -- transaction state ---------------------------------------------------------------------
    @property
    def in_transaction(self):
        return self._tx

    def _begin(self):
        if not self._tx:
            self._raw.execute("BEGIN")
            self._tx = True

    def commit(self):
        if self._tx:
            self._raw.execute("COMMIT")
            self._tx = False

    def rollback(self):
        if self._tx:
            self._raw.execute("ROLLBACK")
            self._tx = False

    def close(self):
        try:
            self.rollback()
        finally:
            if self._release:
                self._release(self._raw)
            else:
                self._raw.close()
            self._raw = None

    # -- running statements -------------------------------------------------------------------
    def _tables_with_id(self):
        if self._id_tables is None:
            cur = self._raw.execute("SELECT table_name FROM information_schema.columns WHERE column_name = 'id' AND table_schema = current_schema()")
            self._id_tables = {r[0] for r in cur.fetchall()}
        return self._id_tables

    def _pragma(self, sql):
        m = re.match(r"\s*PRAGMA\s+table_info\((\w+)\)", sql, re.I)
        if not m:
            return Cursor(None, rows=[])
        cur = self._raw.execute(
            "SELECT ordinal_position - 1, column_name, data_type, 0, column_default, 0 FROM information_schema.columns "
            "WHERE table_name = %s AND table_schema = current_schema() ORDER BY ordinal_position", (m.group(1),))
        names = ["cid", "name", "type", "notnull", "dflt_value", "pk"]
        return Cursor(None, rows=[Row(r, names) for r in cur.fetchall()])

    def execute(self, sql, params=()):
        stripped = sql.strip()
        if re.match(r"PRAGMA\b", stripped, re.I):
            return self._pragma(stripped)
        if re.match(r"BEGIN\s+IMMEDIATE\b", stripped, re.I):
            self._begin()
            self._raw.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_KEY,))
            return Cursor(None, rows=[])
        if re.match(r"(CREATE|DROP)\s+TRIGGER\b", stripped, re.I):
            return Cursor(None, rows=[])           # the audit triggers are installed with the schema
        if re.match(r"(CREATE|ALTER|DROP)\b", stripped, re.I):
            sql = re.sub(r"\bREAL\b", "DOUBLE PRECISION", sql)
            self._id_tables = None
        params = tuple(params) if params is not None else ()
        pg_sql = translate(stripped, with_params=bool(params))
        lastrowid_table = None
        if _DML.match(pg_sql):
            self._begin()
            m = _INSERT.match(stripped)
            if m and "RETURNING" not in pg_sql.upper() and m.group(2).lower() in self._tables_with_id():
                lastrowid_table = m.group(2)
                pg_sql = pg_sql.rstrip().rstrip(";") + " RETURNING id"
        try:
            cur = self._raw.cursor(row_factory=_row_factory)
            cur.execute(pg_sql, params or None)
        except psycopg.Error:
            self.rollback()      # an aborted PostgreSQL transaction accepts nothing further; start clean like SQLite would allow
            raise
        lastrowid = None
        if lastrowid_table:
            rows = cur.fetchall()
            lastrowid = rows[0][0] if rows else None
        return Cursor(cur, lastrowid)

    def executemany(self, sql, seq):
        pg_sql = translate(sql.strip())
        self._begin()
        try:
            cur = self._raw.cursor(row_factory=_row_factory)
            cur.executemany(pg_sql, [tuple(p) for p in seq])
        except psycopg.Error:
            self.rollback()
            raise
        return Cursor(cur)

    def executescript(self, script):
        self.commit()
        self._raw.execute(translate_schema(script))
        self._id_tables = None


# --- opening connections ---------------------------------------------------------------------------

_pools = {}
_lock = threading.Lock()


def _pool(url):
    from psycopg_pool import ConnectionPool

    with _lock:
        if url not in _pools:
            pool = ConnectionPool(url, min_size=1, max_size=8, open=True, timeout=30, kwargs={"autocommit": True, "prepare_threshold": None})
            _pools[url] = pool
        return _pools[url]


def connect(url, schema=None):
    """A connection from the pool. `schema` (tests) points it at a private schema; production uses the default (`public`)."""
    pool = _pool(url)
    raw = pool.getconn()
    # Only the Nexus schema: a table missing from it must fail loudly, never quietly resolve to a same-named table elsewhere.
    raw.execute(f'SET search_path TO "{schema or "public"}"')
    return PgConnection(raw, schema, release=pool.putconn)


def make_schema(url, name):
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(f'CREATE SCHEMA IF NOT EXISTS "{name}"')


def drop_test_schemas(url):
    """Remove every scratch schema a previous test run left behind (they are all named t_<hash>)."""
    with psycopg.connect(url, autocommit=True) as c:
        for (name,) in c.execute("SELECT schema_name FROM information_schema.schemata WHERE schema_name LIKE 't\\_%'").fetchall():
            c.execute(f'DROP SCHEMA "{name}" CASCADE')


def drop_schema(url, name):
    with psycopg.connect(url, autocommit=True) as c:
        c.execute(f'DROP SCHEMA IF EXISTS "{name}" CASCADE')


def schema_for(path):
    """A stable schema name for a test database path."""
    return "t_" + hashlib.sha1(str(path).encode()).hexdigest()[:16]
