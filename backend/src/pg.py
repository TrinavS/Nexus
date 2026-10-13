"""PostgreSQL (Supabase) behind the interface the rest of the backend already uses from sqlite3.

The application was written against sqlite3: `db.execute(sql, params)`, `?` placeholders, rows readable by name or index,
`cursor.lastrowid`, `db.commit()`, `db.in_transaction`. Rather than rewrite ~700 queries, `PgConnection` offers that same
surface and translates the few SQLite-only constructs on the way through (see `translate`). Anything that cannot be
translated mechanically is fixed in the query itself.

Transactions follow sqlite3's rules: reading never opens one, the first INSERT/UPDATE/DELETE does, and `commit()` ends it.
"""
import hashlib
import os
import re
import threading
import time
from decimal import Decimal

import psycopg
from psycopg import errors as pgerrors
from psycopg.adapt import Loader

IntegrityError = pgerrors.IntegrityError
on_commit = None          # set by the response cache: called after every committed write, from any thread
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
    def description(self):
        return self._cur.description if self._cur is not None else ([("x",)] if self._rows is not None else None)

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

    def __init__(self, raw, schema=None, release=None, pool=None):
        self._raw, self._tx, self._release, self._pool = raw, False, release, pool
        self.schema = schema

    def clone(self, timeout=4):
        """A second connection from the same pool, so independent queries can run side by side (each waits on the network separately).
        Raises PoolTimeout quickly if none is free: the caller then does the work on this connection instead of waiting."""
        return PgConnection(self._pool.checkout(self.schema, timeout), self.schema, release=self._pool.putconn, pool=self._pool)

    def _revive(self):
        """The server dropped this connection between requests. Replace it in place (this object keeps its pool slot)."""
        try:
            self._raw.close()
        except Exception:
            pass
        self._raw = self._pool.use_schema(self._pool._open(), self.schema)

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
            if on_commit is not None:
                on_commit()        # saved data changed: cached answers are out of date, wherever the write came from

    def rollback(self):
        if self._tx:
            self._raw.execute("ROLLBACK")
            self._tx = False

    def close(self):
        try:
            self.rollback()
        except Exception:      # the connection may already be dead; it still has to go back to the pool
            self._tx = False
        finally:
            if self._release:
                self._release(self._raw)
            else:
                self._raw.close()
            self._raw = None

    # -- running statements -------------------------------------------------------------------
    def _tables_with_id(self):
        """Tables that have an `id` column (so an INSERT can return it). Looked up once per pool, not once per request."""
        holder = self._pool if self._pool is not None else self
        cached = getattr(holder, "_id_tables", None)
        if cached is None:
            cur = self._raw.execute("SELECT table_name FROM information_schema.columns WHERE column_name = 'id' AND table_schema = current_schema()")
            cached = {r[0] for r in cur.fetchall()}
            holder._id_tables = cached
        return cached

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
        was_in_transaction = self._tx
        try:
            return self._execute(sql, params)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            if was_in_transaction or self._pool is None:
                self._tx = False
                raise                                  # inside a transaction the earlier statements are gone: report it, don't pretend
            self._tx = False
            self._revive()
            return self._execute(sql, params)          # nothing had run yet, so running it once more is safe

    def _execute(self, sql, params=()):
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
            self._forget_tables()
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
        was_in_transaction = self._tx
        seq = [tuple(p) for p in seq]
        try:
            return self._executemany(sql, seq)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            if was_in_transaction or self._pool is None:
                self._tx = False
                raise
            self._tx = False
            self._revive()
            return self._executemany(sql, seq)

    def _executemany(self, sql, seq):
        pg_sql = translate(sql.strip())
        self._begin()
        try:
            cur = self._raw.cursor(row_factory=_row_factory)
            cur.executemany(pg_sql, [tuple(p) for p in seq])
        except psycopg.Error:
            self.rollback()
            raise
        return Cursor(cur)

    def _forget_tables(self):
        (self._pool if self._pool is not None else self)._id_tables = None

    def executescript(self, script):
        self.commit()
        self._raw.execute(translate_schema(script))
        self._forget_tables()


# --- opening connections ---------------------------------------------------------------------------

class PoolTimeout(Exception):
    """Every connection is busy and none became free in time."""


class Pool:
    """A small blocking connection pool.

    Bounded (at most `max_size` connections exist), so the database is never swamped. A connection that has sat idle for a while is
    tested before it is handed out, and a dead one is replaced on the spot in the calling thread, so the server dropping idle
    connections (Supabase's pooler does) costs one reconnect and never leaves a slot stuck. Connections are retired after `max_idle`
    seconds so they rarely get dropped from the far side at all.
    """

    def __init__(self, url, schema=None, max_size=5, timeout=25, max_idle=45, recheck_after=20):
        self.url, self.schema, self.timeout, self.max_idle, self.recheck_after = url, schema, timeout, max_idle, recheck_after
        # Test apps each use a private schema; giving each its own pool would open hundreds of connections. They share one pool and
        # point a connection at their schema when they take it (production has a single schema, set once when the connection opens).
        self.shared = bool(schema) and schema.startswith("t_")
        self._slots = threading.BoundedSemaphore(max_size)
        self._idle = []                       # (connection, time it was returned), most recent last
        self._mutex = threading.Lock()
        self.max_size = max_size
        threading.Thread(target=self._reap, daemon=True, name="pg-idle-reaper").start()

    def _reap(self):
        """Close connections nobody has used for `max_idle` seconds. Without this a quiet process (the dev server's reloader parent,
        a script that finished its work) keeps its connections open for ever, and Supabase only allows 15 clients in total."""
        while True:
            time.sleep(10)
            cutoff = time.time() - self.max_idle
            with self._mutex:
                stale = [e for e in self._idle if e[1] < cutoff]
                self._idle = [e for e in self._idle if e[1] >= cutoff]
            for conn, _ in stale:
                try:
                    conn.close()
                except Exception:
                    pass

    def _open(self):
        """A new connection. Supabase's pooler allows only a handful of clients in total (15 on the free plan, shared by everything
        that connects), so when it says "max clients reached" wait for someone to let go rather than failing the request."""
        deadline = time.time() + self.timeout
        delay = 0.2
        while True:
            try:
                # The schema goes in as a startup option, so it holds for every statement even behind a transaction-mode pooler
                # (which hands each transaction to whichever server connection is free and forgets SET). Only the Nexus schema, so
                # a missing table fails loudly instead of resolving to a same-named one elsewhere.
                return psycopg.connect(self.url, autocommit=True, prepare_threshold=None, connect_timeout=15,
                                       options=f"-c search_path={'public' if self.shared else (self.schema or 'public')}")
            except psycopg.OperationalError as e:
                if "max clients" not in str(e) and "too many" not in str(e).lower() or time.time() > deadline:
                    raise
                time.sleep(delay)
                delay = min(delay * 1.6, 1.5)

    def use_schema(self, conn, schema):
        """Shared (test) pools only: make sure this connection looks at `schema`."""
        if self.shared and getattr(conn, "_nexus_schema", None) != schema:
            conn.execute(f'SET search_path TO "{schema}"')
            conn._nexus_schema = schema
        return conn

    def checkout(self, schema, timeout=None):
        """A connection pointed at `schema`. One the server dropped while it sat idle is replaced once, right here."""
        raw = self.getconn(timeout)
        try:
            try:
                self.use_schema(raw, schema)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                try:
                    raw.close()
                except Exception:
                    pass
                raw = self.use_schema(self._open(), schema)
        except Exception:
            self.putconn(raw)
            raise
        return raw

    def getconn(self, timeout=None):
        if not self._slots.acquire(timeout=self.timeout if timeout is None else timeout):
            raise PoolTimeout(f"couldn't get a database connection after {self.timeout} seconds (all {self.max_size} are busy)")
        try:
            while True:
                with self._mutex:
                    entry = self._idle.pop() if self._idle else None
                if entry is None:
                    return self._open()
                conn, since = entry
                age = time.time() - since
                try:
                    if conn.closed or age > self.max_idle:
                        conn.close()
                        continue
                    if age > self.recheck_after:
                        conn.execute("SELECT 1")          # sat idle: make sure the far side hasn't dropped it
                    return conn
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass
        except BaseException:
            self._slots.release()
            raise

    def putconn(self, conn):
        try:
            if not conn.closed and conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
                with self._mutex:
                    self._idle.append((conn, time.time()))
            else:
                conn.close()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
        finally:
            self._slots.release()

    def stats(self):
        with self._mutex:
            idle = len(self._idle)
        return {"idle": idle, "max": self.max_size}

    def in_use(self):
        # BoundedSemaphore has no public counter; the slots handed out are max_size minus what is free
        free = 0
        while self._slots.acquire(blocking=False):
            free += 1
        for _ in range(free):
            self._slots.release()
        return self.max_size - free


_pools = {}
_lock = threading.Lock()


def pooler_url(url):
    """Supabase's session pooler (port 5432) allows only 15 clients in total, shared by everyone using the project. Its transaction
    pooler (port 6543) allows hundreds, and Nexus works through it: statements outside a transaction are independent, a transaction
    stays on one server connection, and nothing here depends on session state. Switched automatically unless DB_TRANSACTION_POOLER=0."""
    if os.environ.get("DB_TRANSACTION_POOLER", "1") == "1" and "pooler.supabase.com:5432" in url:
        return url.replace("pooler.supabase.com:5432", "pooler.supabase.com:6543")
    return url


def _pool(url, schema=None):
    url = pooler_url(url)
    with _lock:
        key = (url, "t_*" if schema and schema.startswith("t_") else schema)
        if key not in _pools:
            _pools[key] = Pool(url, key[1], max_size=int(os.environ.get("DB_POOL_SIZE", "8")))
        return _pools[key]


def connect(url, schema=None):
    """A connection from the pool for this schema (`schema` is a test's private one; production uses `public`)."""
    pool = _pool(url, schema)
    return PgConnection(pool.checkout(schema), schema, release=pool.putconn, pool=pool)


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
