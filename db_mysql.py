# db_mysql.py - MySQL layer jo SQLite jaisa dikhta hai
# Is file ki wajah se poora software (PC + Web) bina query badle MySQL par chalega.
# - School.py me "import db_mysql as sqlite3" likha hai, isliye wahan ka har
#   sqlite3.connect(...) aur sqlite3.IntegrityError yahin aa jata hai.
# - ? wale placeholder apne aap %s me badal jate hain.
# - AUTOINCREMENT -> AUTO_INCREMENT, INSERT OR REPLACE -> REPLACE,
#   INSERT OR IGNORE -> INSERT IGNORE, CAST AS INTEGER -> CAST AS SIGNED,
#   PRAGMA table_info -> SHOW COLUMNS (SQLite jaisi shape me).
# - Database ka naam / password mysql_config.txt ya env var (MYSQL_HOST,
#   MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DB) se aata hai.
import os, re

try:
    import pymysql
    from pymysql import err as _mysql_err
    IntegrityError = _mysql_err.IntegrityError
    OperationalError = _mysql_err.OperationalError
except Exception:
    pymysql = None
    class IntegrityError(Exception):
        pass
    class OperationalError(Exception):
        pass


def _load_config_file():
    out = {}
    try:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mysql_config.txt")
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    except Exception:
        pass
    return out


def _cfg():
    f = _load_config_file()
    def get(key, default):
        return os.environ.get(key) or f.get(key) or default
    cfg = {
        "host": get("MYSQL_HOST", "localhost"),
        "port": int(get("MYSQL_PORT", "3306")),
        "user": get("MYSQL_USER", "root"),
        "password": get("MYSQL_PASSWORD", ""),
        "database": get("MYSQL_DB", "school_db"),
        "charset": "utf8mb4",
        "autocommit": False,
        # Cloud MySQL (TiDB Cloud) ko TLS chahiye hota hai.
        # Render me MYSQL_SSL=1 set karo to ye ON ho jayega.
        # Local XAMPP par iski zaroorat nahi - wahan MYSQL_SSL set mat karo.
        "cursorclass": pymysql.cursors.Cursor if pymysql else None,
    }
    if get("MYSQL_SSL", "") == "1":
        cfg["ssl_verify_cert"] = True
        cfg["ssl_verify_identity"] = True
    return cfg


def db_info():
    c = _cfg()
    return f"MySQL: {c['host']}:{c['port']} / {c['database']}"


def raw_connect():
    if pymysql is None:
        raise RuntimeError("pymysql install nahi hai - pip install pymysql karo")
    try:
        return pymysql.connect(**_cfg())
    except OperationalError:
        # MySQL server band hai - user ko Hindi me saaf wajah batao
        print()
        print("=" * 62)
        print("  MYSQL SERVER BAND HAI - isliye software nahi khula!")
        print("  Kya karein: RUN_MYSQL.bat chalao (wo MySQL khud start karega),")
        print("  ya XAMPP khol kar MySQL ke saamne START dabao,")
        print("  phir dobara RUN_MYSQL.bat chalao.")
        print("=" * 62)
        print()
        raise


def _replace_placeholders(sql):
    out = []
    i = 0
    q = None
    while i < len(sql):
        c = sql[i]
        if q:
            out.append(c)
            if c == q:
                if q == "'" and i + 1 < len(sql) and sql[i + 1] == "'":
                    out.append(sql[i + 1])
                    i += 2
                    continue
                q = None
        else:
            if c in ("'", '"'):
                q = c
                out.append(c)
            elif c == "?":
                out.append("%s")
            else:
                out.append(c)
        i += 1
    return "".join(out)


# MySQL me reserved shabd jo School.py me column naam bhi hain (jaise condition).
# Inhe backtick me daalna padta hai, warna "1064 syntax error" aata hai.
# Pattern is tarah banaye hain taaki asli SQL keyword (ORDER BY, PRIMARY KEY,
# GROUP BY, CHECK(...), RANK(...)) kabhi na bigde.
_RESERVED_PATTERNS = [
    (r"\bcondition\b", "`condition`"),
    (r"\bvalue\b", "`value`"),
    (r"\border\b(?!\s+BY\b)", "`order`"),
    (r"\bgroup\b(?!\s+BY\b)", "`group`"),
    (r"(?<!PRIMARY\s)(?<!FOREIGN\s)\bkey\b(?!\s*\()", "`key`"),
    (r"\bcheck\b(?!\s*\()", "`check`"),
    (r"\brank\b(?!\s*\()", "`rank`"),
]

def _quote_reserved(sql):
    # '...' ya "..." ke andar wale text (jaise 'Good Condition') ko HAATH NAHI lagana,
    # sirf bahar wale SQL hisse me naam badlo.
    out = []
    i = 0
    q = None
    seg_start = 0
    def flush(end):
        seg = sql[seg_start:end]
        for pat, rep in _RESERVED_PATTERNS:
            seg = re.sub(pat, rep, seg, flags=re.I)
        out.append(seg)
    while i < len(sql):
        c = sql[i]
        if q:
            if c == q:
                if q == "'" and i + 1 < len(sql) and sql[i + 1] == "'":
                    i += 2
                    continue
                # quote band hui - aage ka hissa phir SQL hai
                out.append(sql[seg_start:i + 1])
                seg_start = i + 1
                q = None
        else:
            if c in ("'", '"'):
                flush(i)
                q = c
                seg_start = i
        i += 1
    if q:
        out.append(sql[seg_start:])
    else:
        flush(len(sql))
    return "".join(out)



def _varchar_for_key_columns(s):
    """CREATE TABLE me table-level UNIQUE(...)/PRIMARY KEY(...)/KEY(...) me aane wale
    TEXT columns ko VARCHAR(255) bana do, warna MySQL 1170 galti deta hai:
    BLOB/TEXT column used in key specification without a key length."""
    m = re.match(r"(?is)\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?\s*\(", s)
    if not m:
        return s
    start = m.end() - 1  # '(' ki position
    depth = 0
    end = None
    for i in range(start, len(s)):
        if s[i] == "(":
            depth += 1
        elif s[i] == ")":
            depth -= 1
            if depth == 0:
                end = i
                break
    if end is None:
        return s
    body = s[start + 1:end]
    parts = _split_top_commas(body)
    key_cols = set()
    for part in parts:
        p = part.strip()
        up = p.upper()
        if up.startswith(("PRIMARY", "UNIQUE", "KEY", "INDEX", "CONSTRAINT", "FOREIGN")):
            for grp in re.findall(r"\(([^()]*)\)", p):
                for c in grp.split(","):
                    c = c.strip()
                    if not c:
                        continue
                    c = re.split(r"\(", c)[0].strip().strip("`\"'")
                    c = c.split()[0] if c.split() else c
                    if c:
                        key_cols.add(c.lower())
    if not key_cols:
        return s
    new_parts = []
    for part in parts:
        p = part.strip()
        up = p.upper()
        if up.startswith(("PRIMARY", "UNIQUE", "KEY", "INDEX", "CONSTRAINT", "FOREIGN", "CHECK")):
            new_parts.append(part)
            continue
        cm = re.match(r"\s*[`\"]?(\w+)[`\"]?\s+TEXT\b", p, re.I)
        if cm and cm.group(1).lower() in key_cols:
            part = re.sub(r"(?i)\bTEXT\b", "VARCHAR(255)", part, count=1)
        new_parts.append(part)
    return s[:start + 1] + ", ".join(new_parts) + s[end:]


def translate_sql(sql):
    s = sql
    s = re.sub(r"(?i)\bAS\s+INTEGER\b", "AS SIGNED", s)
    s = re.sub(r"(?i)\bAS\s+TEXT\b", "AS CHAR", s)
    s = re.sub(r"(?i)\bAS\s+REAL\b", "AS DECIMAL(10,2)", s)
    s = re.sub(r"(?i)\bAUTOINCREMENT\b", "AUTO_INCREMENT", s)
    s = re.sub(r"(?i)\bINSERT\s+OR\s+REPLACE\b", "REPLACE", s)
    s = re.sub(r"(?i)\bINSERT\s+OR\s+IGNORE\b", "INSERT IGNORE", s)
    # SQLite strftime('%Y-%m-%d', col) -> MySQL DATE_FORMAT(col, '%%Y-%%m-%%d')
    # (pymysql me % ko %% likhna padta hai, isliye format me %% aayega)
    def _fmt(m):
        fmt = m.group(1).replace("%", "%%")
        return f"DATE_FORMAT({m.group(2)}, '{fmt}')"
    s = re.sub(r"(?i)strftime\s*\(\s*'([^']*)'\s*,\s*([^)]+)\)", _fmt, s)
    if s.lstrip().upper().startswith(("CREATE", "ALTER")):
        # MySQL me TEXT column par DEFAULT nahi chalta -> VARCHAR(255) bana do
        # (TEXT DEFAULT aur TEXT NOT NULL DEFAULT dono pakde jayenge)
        s = re.sub(r"(?i)\bTEXT(\s+NOT\s+NULL)?\s+DEFAULT\b", r"VARCHAR(255)\1 DEFAULT", s)
        # Table-level UNIQUE(...)/PRIMARY KEY(...) me aane wale TEXT columns -> VARCHAR(255)
        # (warna MySQL 1170: BLOB/TEXT column used in key specification)
        s = _varchar_for_key_columns(s)
        # Inline UNIQUE / PRIMARY KEY wale TEXT column -> VARCHAR(255) bana kar UNIQUE/PK rakho
        # (pehle UNIQUE hata diya jata tha, isse uniqueness khatam ho jati thi)
        def _inline_key(m):
            seg = m.group(0)
            seg = re.sub(r"(?i)\bTEXT\b", "VARCHAR(255)", seg, count=1)
            return seg
        s = re.sub(r"(?i)\b\w+\s+TEXT[^,)]*?\s+(?:UNIQUE|PRIMARY\s+KEY)\b", _inline_key, s)
    s = _quote_reserved(s)
    # SQLite ON CONFLICT(col) DO UPDATE SET ... -> MySQL ON DUPLICATE KEY UPDATE ...
    # (Fees save me save_due() isi ko use karta hai. _quote_reserved ke BAAD isliye,
    #  taaki KEY shabd backtick me na jaye - warna 'ON DUPLICATE `key` UPDATE' ban jata.)
    s = re.sub(r"(?i)\s+ON\s+CONFLICT\s*\([^)]*\)\s+DO\s+UPDATE\s+SET\s+", " ON DUPLICATE KEY UPDATE ", s)
    s = _replace_placeholders(s)
    return s



def _split_top_commas(body):
    parts, cur, depth, q = [], [], 0, None
    for ch in body:
        if q:
            cur.append(ch)
            if ch == q:
                q = None
        elif ch in ("'", '"', '`'):
            q = ch
            cur.append(ch)
        elif ch == '(':
            depth += 1
            cur.append(ch)
        elif ch == ')':
            depth -= 1
            cur.append(ch)
        elif ch == ',' and depth == 0:
            parts.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append(''.join(cur))
    return parts

def _sync_create_table_columns(real_cur, sql):
    """CREATE TABLE chala to table ban gaya, lekin agar table pehle se tha to
    usme naye column (jaise users.created_at) nahi jude honge. Yahan har column
    ki jaanch karke jo kami hai use ALTER TABLE se jod dete hain."""
    m = re.match(r"(?i)\s*CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?\s*\((.*)\)\s*;?\s*$", sql, re.S)
    if not m:
        return
    table, body = m.group(1), m.group(2)
    for part in _split_top_commas(body):
        p = part.strip()
        if not p:
            continue
        if p.upper().startswith(("PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "KEY", "INDEX", "CONSTRAINT")):
            continue  # ye column nahi, constraint hai
        cm = re.match(r"[`\"]?(\w+)[`\"]?\s+(.*)$", p, re.S)
        if not cm:
            continue
        col, cdef = cm.group(1), cm.group(2).strip()
        # naye column me PRIMARY KEY / AUTO_INCREMENT / UNIQUE nahi daal sakte
        cdef = re.sub(r"(?i)\bPRIMARY\s+KEY\b", "", cdef)
        cdef = re.sub(r"(?i)\bAUTO_INCREMENT\b", "", cdef)
        cdef = re.sub(r"(?i)\bUNIQUE\b", "", cdef)
        cdef = re.sub(r"(?i)\bTEXT(\s+NOT\s+NULL)?\s+DEFAULT\s+(?:'(?:[^']|'')*'|\"(?:[^\"]*)\"|[^\s,)]+)", r"TEXT\1", cdef)
        cdef = re.sub(r"\s+", " ", cdef).strip().strip(",")
        if not cdef:
            continue
        try:
            real_cur.execute("SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s", (table, col))
            if real_cur.fetchone():
                continue  # column pehle se hai
        except Exception:
            continue
        try:
            real_cur.execute(f"ALTER TABLE `{table}` ADD COLUMN `{col}` {cdef}")
        except Exception:
            pass

class _Cursor:
    def __init__(self, real):
        self._real = real
        self._buffer = None
        self._buf_i = 0

    @property
    def lastrowid(self):
        return self._real.lastrowid

    @property
    def description(self):
        return self._real.description

    @property
    def rowcount(self):
        if self._buffer is not None:
            return len(self._buffer)
        return self._real.rowcount

    def execute(self, sql, params=None):
        s = sql.strip()
        if re.match(r"(?i)PRAGMA\s+foreign_keys", s):
            self._buffer = []
            self._buf_i = 0
            return self
        m = re.match(r"(?i)PRAGMA\s+table_info\((\w+)\)", s)
        if m:
            self._real.execute(f"SHOW COLUMNS FROM {m.group(1)}")
            rows = self._real.fetchall()
            # SQLite jaisi shape: (cid, name, type, notnull, default, pk)
            self._buffer = [(i, r[0], r[1] or "", 0, r[4], 1 if r[3] == "PRI" else 0)
                            for i, r in enumerate(rows)]
            self._buf_i = 0
            return self
        m = re.match(r"(?i)SELECT\s+sql\s+FROM\s+sqlite_master\s+WHERE\s+type\s*=\s*'table'\s+AND\s+name\s*=\s*'(\w+)'", s)
        if m:
            self._real.execute(f"SHOW CREATE TABLE {m.group(1)}")
            r = self._real.fetchone()
            self._buffer = [(r[1] if r else "",)]
            self._buf_i = 0
            return self
        t = translate_sql(sql)
        self._buffer = None
        if params is None:
            self._real.execute(t)
        else:
            self._real.execute(t, params)
        # CREATE TABLE chala to koi column reh gaya ho to jod do (users.created_at jaisa case)
        if t.lstrip().upper().startswith("CREATE TABLE"):
            try:
                _sync_create_table_columns(self._real, t)
            except Exception:
                pass
        return self

    def executemany(self, sql, seq):
        t = translate_sql(sql)
        self._buffer = None
        return self._real.executemany(t, seq)

    def fetchall(self):
        if self._buffer is not None:
            out = self._buffer[self._buf_i:]
            self._buf_i = len(self._buffer)
            return out
        return self._real.fetchall()

    def fetchone(self):
        if self._buffer is not None:
            if self._buf_i < len(self._buffer):
                r = self._buffer[self._buf_i]
                self._buf_i += 1
                return r
            return None
        return self._real.fetchone()

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        try:
            self._real.close()
        except Exception:
            pass


class _Connection:
    def __init__(self, real):
        self._real = real

    def cursor(self):
        return _Cursor(self._real.cursor())

    def execute(self, sql, params=None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def executemany(self, sql, seq):
        cur = self.cursor()
        cur.executemany(sql, seq)
        return cur

    def commit(self):
        return self._real.commit()

    def rollback(self):
        return self._real.rollback()

    def close(self):
        return self._real.close()


def connect(*args, **kwargs):
    # Purana code sqlite3.connect("school.db") ya sqlite3.connect("file:...?mode=ro", uri=True)
    # bhejta tha - MySQL me file ka koi kaam nahi, sab ignore karke server se jodo.
    return _Connection(raw_connect())


def _esc_val(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return repr(v)
    return "'" + str(v).replace("\\", "\\\\").replace("'", "''").replace("\n", "\\n").replace("\r", "\\r") + "'"


def dump_database(dest):
    # Poora MySQL database .sql file me (Backup button isi ko bulata hai)
    try:
        con = raw_connect()
        cur = con.cursor()
        cur.execute("SHOW TABLES")
        tables = [r[0] for r in cur.fetchall()]
        lines = []
        for t in tables:
            cur.execute(f"SHOW CREATE TABLE `{t}`")
            lines.append(cur.fetchone()[1] + ";")
            cur.execute(f"SELECT * FROM `{t}`")
            cols = [d[0] for d in cur.description]
            for row in cur.fetchall():
                vals = ", ".join(_esc_val(x) for x in row)
                lines.append(f"INSERT INTO `{t}` ({', '.join('`' + c + '`' for c in cols)}) VALUES ({vals});")
        con.close()
        with open(dest, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return True
    except Exception as e:
        print("dump_database fail:", e)
        return False


def restore_from_dump(src):
    try:
        with open(src, encoding="utf-8") as f:
            data = f.read()
        con = raw_connect()
        cur = con.cursor()
        stmts = [x.strip() for x in re.split(r";\s*\n", data) if x.strip()]
        for st in stmts:
            cur.execute(st)
        con.commit()
        con.close()
        return True
    except Exception as e:
        print("restore_from_dump fail:", e)
        return False


def restore_sqlite_file(path):
    # Purani school.db (SQLite file) ka saara data MySQL me daalo. INSERT IGNORE hai,
    # isliye dobara chalane par purana data double nahi hoga.
    import sqlite3 as _lite
    try:
        lite = _lite.connect(f"file:{path}?mode=ro", uri=True)
        lcur = lite.cursor()
        tables = [r[0] for r in lcur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()]
        con = raw_connect()
        cur = con.cursor()
        for t in tables:
            try:
                lcur.execute(f'SELECT * FROM "{t}"')
                cols = [d[0] for d in lcur.description]
                rows = lcur.fetchall()
            except Exception:
                continue
            for row in rows:
                ph = ", ".join(["%s"] * len(cols))
                colsql = ", ".join(f"`{c}`" for c in cols)
                try:
                    cur.execute(f"INSERT IGNORE INTO `{t}` ({colsql}) VALUES ({ph})", tuple(row))
                except Exception:
                    pass
        con.commit()
        con.close()
        lite.close()
        return True
    except Exception as e:
        print("restore_sqlite_file fail:", e)
        return False
