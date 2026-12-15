"""Esquema sintético: unión de los M-Schema de los casos -> DDL PostgreSQL."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TYPE_MAP = [
    (re.compile(r"^INTEGER$|^INT$|^BIGINT$|^SMALLINT$", re.I), lambda m, t: "integer"),
    (re.compile(r"^DECIMAL\((\d+),(\d+)\)$|^NUMERIC\((\d+),(\d+)\)$", re.I),
     lambda m, t: f"numeric({m.group(1) or m.group(3)},{m.group(2) or m.group(4)})"),
    (re.compile(r"^VARCHAR\((\d+)\)$", re.I), lambda m, t: f"varchar({m.group(1)})"),
    (re.compile(r"^TIMESTAMP$", re.I), lambda m, t: "timestamp"),
    (re.compile(r"^DATE$", re.I), lambda m, t: "date"),
    (re.compile(r"^BOOLEAN$", re.I), lambda m, t: "boolean"),
    (re.compile(r"^TEXT$", re.I), lambda m, t: "text"),
]


@dataclass
class Column:
    name: str
    raw_type: str
    pk: bool = False
    nullable: bool = False

    @property
    def pg_type(self) -> str:
        for rx, fn in TYPE_MAP:
            m = rx.match(self.raw_type.strip())
            if m:
                return fn(m, self.raw_type)
        return "text"  # tipos enumerados (p. ej. supply_type): limitación documentada

    @property
    def max_len(self):
        m = re.match(r"varchar\((\d+)\)", self.pg_type)
        return int(m.group(1)) if m else None

    @property
    def kind(self) -> str:
        t = self.pg_type
        if t == "integer":
            return "int"
        if t.startswith("numeric"):
            return "num"
        if t in ("timestamp", "date", "boolean"):
            return t
        return "text"


@dataclass
class Table:
    name: str
    columns: dict = field(default_factory=dict)


def _split_type_flags(rest: str):
    depth, cut = 0, len(rest)
    for i, ch in enumerate(rest):
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            cut = i
            break
    return rest[:cut].strip(), rest[cut:].lower()


def parse_mschema(text: str):
    tables, fks = {}, set()
    for name, body in re.findall(r"# Table: (\w+)\s*\n\[(.*?)\n\]", text, re.S):
        t = tables.setdefault(name, Table(name))
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            if not (line.startswith("(") and line.endswith(")")):
                continue
            inner = line[1:-1]
            col, _, rest = inner.partition(":")
            typ, flags = _split_type_flags(rest)
            t.columns[col.strip()] = Column(col.strip(), typ, "primary key" in flags, "nullable" in flags)
    m = re.search(r"〖Foreign keys〗\n(.*?)(?:\n\n|$)", text, re.S)
    if m:
        for line in m.group(1).splitlines():
            fk = re.match(r"\s*(\w+)\.(\w+)=(\w+)\.(\w+)", line)
            if fk:
                fks.add(fk.groups())
    return tables, fks


def merge_schemas(texts):
    tables, fks = {}, set()
    for text in texts:
        t2, f2 = parse_mschema(text)
        fks |= f2
        for name, tbl in t2.items():
            cur = tables.setdefault(name, Table(name))
            for c, col in tbl.columns.items():
                prev = cur.columns.get(c)
                if prev is None:
                    cur.columns[c] = col
                else:
                    prev.pk = prev.pk or col.pk
                    prev.nullable = prev.nullable or col.nullable
    # una FK solo es válida si ambas columnas existen
    fks = {fk for fk in fks if fk[0] in tables and fk[2] in tables and fk[1] in tables[fk[0]].columns
           and fk[3] in tables[fk[2]].columns}
    for t in tables.values():
        if "id" in t.columns:
            t.columns["id"].pk = True
            t.columns["id"].nullable = False
    return tables, fks


def topo_order(tables, fks):
    deps = {t: {fk[2] for fk in fks if fk[0] == t and fk[2] != t} for t in tables}
    order, done = [], set()
    while len(order) < len(tables):
        ready = sorted(t for t in tables if t not in done and deps[t] <= done)
        if not ready:  # ciclo: romper por orden alfabético
            ready = [sorted(t for t in tables if t not in done)[0]]
        for t in ready:
            order.append(t)
            done.add(t)
    return order


def to_ddl(tables, fks, schema_name: str) -> list[str]:
    if not re.fullmatch(r"xiyan_eq_[a-z0-9_]+", schema_name):
        raise ValueError("Nombre de esquema no permitido")
    stmts = [f'CREATE SCHEMA "{schema_name}"']
    for name in topo_order(tables, fks):
        t = tables[name]
        cols = []
        for c in t.columns.values():
            null = "" if c.nullable else " NOT NULL"
            cols.append(f'"{c.name}" {c.pg_type}{null}')
        pk = [c.name for c in t.columns.values() if c.pk]
        if pk:
            cols.append("PRIMARY KEY (" + ", ".join(f'"{p}"' for p in pk) + ")")
        stmts.append(f'CREATE TABLE "{schema_name}"."{name}" (' + ", ".join(cols) + ")")
    for (t, c, rt, rc) in sorted(fks):
        if t == rt:
            continue  # autorreferencias sin FK física para permitir datos en cualquier orden
        stmts.append(f'ALTER TABLE "{schema_name}"."{t}" ADD FOREIGN KEY ("{c}") '
                     f'REFERENCES "{schema_name}"."{rt}" ("{rc}")')
    return stmts
