"""Read-only ANSI SQL semantic query shell over ``OntologyRuntime``.

Pluggable M2 production shell (not imported by Pure Runtime core) that gives AI
agents, MCP clients, and analytical callers a standard read-only ANSI SQL subset
while enforcing every ontology security and semantic invariant automatically:

1. **Fail-Closed Read-Only AST**: Strict zero-dependency recursive-descent parser
   accepting a single ``SELECT`` (with optional non-recursive ``WITH`` CTEs).
   Mutations (``INSERT``, ``UPDATE``, ``DELETE``, ``DROP``, ``PRAGMA``, ...),
   multi-statements, locking clauses, and physical storage/system tables
   (``ontology_objects``, ``sqlite_master``, ``pg_*``, ``information_schema``)
   are hard-rejected before touching storage.
2. **Automatic Actor RLS & ScopedView**: Every referenced ``ObjectType`` is
   resolved through ``OntologySpec`` (and optional ``ScopedViewSpec``) and loaded
   strictly via ``runtime.query_objects(cls, actor, filters=safe_pushdown)``.
   Unauthorized rows are physically excluded before ``JOIN``, ``WHERE``,
   ``GROUP BY``, ``HAVING``, ``ORDER BY``, or ``COUNT(*)``.
3. **Column Masking + Anti-Side-Channel Gate**: Columns declared in
   ``__masked_fields__`` for which ``actor.role`` lacks plaintext clearance may
   only appear as direct projections (returning masked placeholders); referencing
   them in ``WHERE``, ``JOIN ON``, ``GROUP BY``, ``HAVING``, ``ORDER BY``,
   ``SELECT DISTINCT``, aggregates, or scalar expressions is hard-blocked with
   ``SQL_MASKED_FIELD_PREDICATE_FORBIDDEN`` (including taint propagation through
   ``WITH`` CTEs).
4. **Object-Identity Deduplicated Aggregation (``SUM(x BY Object)``)**:
   Prevents 1-to-N join fan-out double counting by deduplicating aggregate inputs
   within each ``GROUP BY`` bucket by canonical ``(object_type, primary_key)``
   identity before applying ``SUM`` / ``AVG`` / ``MIN`` / ``MAX`` / ``COUNT``.
5. **Safe Predicate Pushdown**: Top-level non-masked ``AND`` equality predicates
   on non-nullable join relations are pushed down into ``OntologyStore.load_all``
   via ``safe_pushdown_filters()`` so PostgreSQL 16 hits partition pruning and
   B-tree expression indexes automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import re
from typing import Any, Mapping, Sequence

from .osdk import resolve_scoped_names
from .runtime import OntologyRuntime
from .spec import (
    Actor,
    InvariantError,
    ObjectType,
    OntologySpec,
    PermissionDeniedError,
    ScopedViewSpec,
    extract_value_object_meta,
)
from .store import safe_pushdown_filters

__all__ = [
    "SQL_WRITE_FORBIDDEN",
    "SQL_MULTI_STATEMENT_FORBIDDEN",
    "SQL_UNSUPPORTED_SYNTAX",
    "SQL_INTERNAL_TABLE_FORBIDDEN",
    "SQL_UNKNOWN_OBJECT_TYPE",
    "SQL_UNKNOWN_FIELD",
    "SQL_AMBIGUOUS_FIELD",
    "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN",
    "SQL_INVALID_DEDUP_GRAIN",
    "SQL_DEDUP_GRAIN_CONFLICT",
    "SQL_UNGROUPED_COLUMN",
    "SQL_ROW_LIMIT_EXCEEDED",
    "SqlQueryResult",
    "OntologySqlShell",
    "execute_semantic_sql",
    "describe_sql_schema",
]

# Structured error codes
SQL_WRITE_FORBIDDEN = "SQL_WRITE_FORBIDDEN"
SQL_MULTI_STATEMENT_FORBIDDEN = "SQL_MULTI_STATEMENT_FORBIDDEN"
SQL_UNSUPPORTED_SYNTAX = "SQL_UNSUPPORTED_SYNTAX"
SQL_INTERNAL_TABLE_FORBIDDEN = "SQL_INTERNAL_TABLE_FORBIDDEN"
SQL_UNKNOWN_OBJECT_TYPE = "SQL_UNKNOWN_OBJECT_TYPE"
SQL_UNKNOWN_FIELD = "SQL_UNKNOWN_FIELD"
SQL_AMBIGUOUS_FIELD = "SQL_AMBIGUOUS_FIELD"
SQL_MASKED_FIELD_PREDICATE_FORBIDDEN = "SQL_MASKED_FIELD_PREDICATE_FORBIDDEN"
SQL_INVALID_DEDUP_GRAIN = "SQL_INVALID_DEDUP_GRAIN"
SQL_DEDUP_GRAIN_CONFLICT = "SQL_DEDUP_GRAIN_CONFLICT"
SQL_UNGROUPED_COLUMN = "SQL_UNGROUPED_COLUMN"
SQL_ROW_LIMIT_EXCEEDED = "SQL_ROW_LIMIT_EXCEEDED"

_FORBIDDEN_LEADING_KEYWORDS: frozenset[str] = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "DROP",
        "ALTER",
        "CREATE",
        "REPLACE",
        "TRUNCATE",
        "GRANT",
        "REVOKE",
        "PRAGMA",
        "ATTACH",
        "DETACH",
        "COPY",
        "CALL",
        "EXEC",
        "EXECUTE",
        "MERGE",
        "VACUUM",
        "SET",
        "DO",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT",
        "RELEASE",
        "ANALYZE",
        "REINDEX",
        "LOCK",
        "UNLOCK",
        "EXPLAIN",
        "SHOW",
        "USE",
    }
)

_FORBIDDEN_INTERNAL_TABLES: frozenset[str] = frozenset(
    {
        "ontology_objects",
        "ontology_links",
        "ontology_overlay",
        "ontology_action_runs",
        "ontology_registry",
        "ontology_write_gate",
        "sqlite_master",
        "sqlite_schema",
        "sqlite_temp_master",
        "sqlite_temp_schema",
        "information_schema",
        "pg_catalog",
        "pg_tables",
        "pg_class",
        "pg_namespace",
        "pg_roles",
        "pg_shadow",
        "pg_user",
        "pg_stat_activity",
    }
)

_CLAUSE_BREAK_KEYWORDS: frozenset[str] = frozenset(
    {
        "WHERE",
        "JOIN",
        "INNER",
        "LEFT",
        "RIGHT",
        "FULL",
        "OUTER",
        "CROSS",
        "NATURAL",
        "ON",
        "USING",
        "GROUP",
        "HAVING",
        "ORDER",
        "LIMIT",
        "OFFSET",
        "UNION",
        "INTERSECT",
        "EXCEPT",
        "INTO",
        "FOR",
        "FROM",
        "SET",
        "VALUES",
        "SELECT",
    }
)

_AGGREGATE_FUNCS: frozenset[str] = frozenset({"COUNT", "SUM", "AVG", "MIN", "MAX"})

_SCALAR_FUNCS: frozenset[str] = frozenset(
    {
        "COALESCE",
        "NULLIF",
        "LOWER",
        "UPPER",
        "TRIM",
        "LENGTH",
        "SUBSTR",
        "SUBSTRING",
        "CONCAT",
        "ABS",
        "ROUND",
        "FLOOR",
        "CEIL",
        "CEILING",
        "LINKED",
    }
)

_CAST_TARGETS: frozenset[str] = frozenset(
    {"INT", "INTEGER", "BIGINT", "FLOAT", "REAL", "DOUBLE", "NUMERIC", "DECIMAL", "TEXT", "VARCHAR", "CHAR", "STRING", "BOOL", "BOOLEAN"}
)


# ---------------------------------------------------------------------------
# Public result container
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class SqlQueryResult:
    """Structured, JSON-serializable result of a read-only semantic SQL query."""

    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    referenced_object_types: list[str]
    masked_columns_applied: list[str]
    deduplicated_aggregates: list[dict[str, str]]
    pushdown_predicates: dict[str, dict[str, Any]]
    compiled_plan: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "columns": list(self.columns),
            "rows": [dict(r) for r in self.rows],
            "row_count": self.row_count,
            "truncated": self.truncated,
            "referenced_object_types": list(self.referenced_object_types),
            "masked_columns_applied": list(self.masked_columns_applied),
            "deduplicated_aggregates": [dict(d) for d in self.deduplicated_aggregates],
            "pushdown_predicates": {
                k: dict(v) for k, v in self.pushdown_predicates.items()
            },
            "compiled_plan": dict(self.compiled_plan),
        }


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _Token:
    kind: str  # IDENT, NUMBER, STRING, OP, LPAREN, RPAREN, COMMA, DOT, SEMI, STAR, EOF
    value: Any
    text: str
    pos: int
    quoted: bool = False


def _tokenize(sql: str) -> list[_Token]:
    tokens: list[_Token] = []
    n = len(sql)
    i = 0

    while i < n:
        ch = sql[i]

        # Whitespace
        if ch.isspace():
            i += 1
            continue

        # Single-line comment -- ...
        if ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            continue

        # Block comment /* ... */
        if ch == "/" and i + 1 < n and sql[i + 1] == "*":
            end = sql.find("*/", i + 2)
            if end < 0:
                raise InvariantError(
                    "unterminated SQL block comment",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            i = end + 2
            continue

        # Single-quoted string literal
        if ch == "'":
            start = i
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = sql[i]
                if c == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        buf.append("'")
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise InvariantError(
                    f"unterminated string literal at position {start}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            val = "".join(buf)
            tokens.append(_Token("STRING", val, val, start, quoted=True))
            continue

        # Double-quoted identifier
        if ch == '"':
            start = i
            i += 1
            buf = []
            closed = False
            while i < n:
                c = sql[i]
                if c == '"':
                    if i + 1 < n and sql[i + 1] == '"':
                        buf.append('"')
                        i += 2
                        continue
                    i += 1
                    closed = True
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise InvariantError(
                    f"unterminated quoted identifier at position {start}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            ident = "".join(buf)
            if not ident:
                raise InvariantError(
                    f"empty quoted identifier at position {start}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            tokens.append(_Token("IDENT", ident, ident, start, quoted=True))
            continue

        # Numbers
        if ch.isdigit() or (ch == "." and i + 1 < n and sql[i + 1].isdigit()):
            start = i
            is_float = False
            while i < n and sql[i].isdigit():
                i += 1
            if i < n and sql[i] == ".":
                is_float = True
                i += 1
                while i < n and sql[i].isdigit():
                    i += 1
            if i < n and sql[i] in ("e", "E"):
                is_float = True
                i += 1
                if i < n and sql[i] in ("+", "-"):
                    i += 1
                exp_start = i
                while i < n and sql[i].isdigit():
                    i += 1
                if i == exp_start:
                    raise InvariantError(
                        f"malformed numeric literal at position {start}",
                        code=SQL_UNSUPPORTED_SYNTAX,
                    )
            raw = sql[start:i]
            val = float(raw) if is_float else int(raw)
            tokens.append(_Token("NUMBER", val, raw, start))
            continue

        # Identifiers / keywords
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (sql[i].isalnum() or sql[i] == "_"):
                i += 1
            raw = sql[start:i]
            tokens.append(_Token("IDENT", raw, raw, start, quoted=False))
            continue

        # Two-character operators
        two = sql[i : i + 2]
        if two in ("<=", ">=", "<>", "!=", "||"):
            tokens.append(_Token("OP", two, two, i))
            i += 2
            continue

        # Single-character punctuation / operators
        if ch == "(":
            tokens.append(_Token("LPAREN", ch, ch, i))
            i += 1
            continue
        if ch == ")":
            tokens.append(_Token("RPAREN", ch, ch, i))
            i += 1
            continue
        if ch == ",":
            tokens.append(_Token("COMMA", ch, ch, i))
            i += 1
            continue
        if ch == ".":
            tokens.append(_Token("DOT", ch, ch, i))
            i += 1
            continue
        if ch == ";":
            tokens.append(_Token("SEMI", ch, ch, i))
            i += 1
            continue
        if ch == "*":
            tokens.append(_Token("STAR", ch, ch, i))
            i += 1
            continue
        if ch in ("=", "<", ">", "+", "-", "/", "%"):
            tokens.append(_Token("OP", ch, ch, i))
            i += 1
            continue

        raise InvariantError(
            f"unexpected character {ch!r} at position {i}",
            code=SQL_UNSUPPORTED_SYNTAX,
        )

    tokens.append(_Token("EOF", "", "", n))
    return tokens


# ---------------------------------------------------------------------------
# AST nodes
# ---------------------------------------------------------------------------
class _Expr:
    pass


@dataclass(frozen=True)
class _Literal(_Expr):
    value: Any


@dataclass(frozen=True)
class _ColumnRef(_Expr):
    qualifier: str | None
    name: str


@dataclass(frozen=True)
class _UnaryOp(_Expr):
    op: str  # '+', '-', 'NOT'
    operand: _Expr


@dataclass(frozen=True)
class _BinaryOp(_Expr):
    op: str
    left: _Expr
    right: _Expr


@dataclass(frozen=True)
class _IsNullExpr(_Expr):
    expr: _Expr
    negated: bool


@dataclass(frozen=True)
class _InExpr(_Expr):
    expr: _Expr
    values: tuple[_Expr, ...]
    negated: bool


@dataclass(frozen=True)
class _BetweenExpr(_Expr):
    expr: _Expr
    low: _Expr
    high: _Expr
    negated: bool


@dataclass(frozen=True)
class _LikeExpr(_Expr):
    expr: _Expr
    pattern: _Expr
    negated: bool
    case_insensitive: bool


@dataclass(frozen=True)
class _CaseExpr(_Expr):
    base: _Expr | None
    branches: tuple[tuple[_Expr, _Expr], ...]
    else_expr: _Expr | None


@dataclass(frozen=True)
class _CastExpr(_Expr):
    expr: _Expr
    target_type: str


@dataclass(frozen=True)
class _FuncCall(_Expr):
    name: str
    args: tuple[_Expr, ...]


@dataclass(frozen=True)
class _AggregateCall(_Expr):
    func: str  # COUNT, SUM, AVG, MIN, MAX
    arg: _Expr | None  # None for COUNT(*) or COUNT(BY target)
    distinct: bool
    by_target: str | None  # object alias or object type name for BY-Object dedup


@dataclass(frozen=True)
class _SelectItem:
    expr: _Expr | None  # None for star items
    alias: str | None
    star_qualifier: str | None = None  # None for plain expr or bare '*', str for 'a.*'
    is_star: bool = False


@dataclass(frozen=True)
class _TableRef:
    table_name: str
    schema_name: str | None
    alias: str


@dataclass(frozen=True)
class _JoinClause:
    join_type: str  # INNER, LEFT, RIGHT, CROSS
    table: _TableRef
    on_expr: _Expr | None


@dataclass(frozen=True)
class _OrderItem:
    expr: _Expr
    direction: str  # ASC, DESC
    nulls_order: str | None  # FIRST, LAST, None


@dataclass(frozen=True)
class _SelectStmt:
    ctes: tuple[tuple[str, "_SelectStmt"], ...]
    distinct: bool
    select_items: tuple[_SelectItem, ...]
    from_table: _TableRef | None
    joins: tuple[_JoinClause, ...]
    where_expr: _Expr | None
    group_by: tuple[_Expr, ...]
    having_expr: _Expr | None
    order_by: tuple[_OrderItem, ...]
    limit: int | None
    offset: int


# ---------------------------------------------------------------------------
# Recursive-descent parser (strict read-only ANSI SQL subset)
# ---------------------------------------------------------------------------
class _Parser:
    def __init__(self, tokens: list[_Token]) -> None:
        self.tokens = tokens
        self.pos = 0

    def _peek(self, offset: int = 0) -> _Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def _advance(self) -> _Token:
        tok = self._peek()
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _is_kw(self, kw: str, offset: int = 0) -> bool:
        tok = self._peek(offset)
        return tok.kind == "IDENT" and not tok.quoted and tok.text.upper() == kw

    def _match_kw(self, kw: str) -> bool:
        if self._is_kw(kw):
            self._advance()
            return True
        return False

    def _expect_kw(self, kw: str) -> None:
        if not self._match_kw(kw):
            tok = self._peek()
            raise InvariantError(
                f"expected keyword {kw}, got {tok.text or tok.kind!r} at position {tok.pos}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )

    def _expect_kind(self, kind: str) -> _Token:
        tok = self._peek()
        if tok.kind != kind:
            raise InvariantError(
                f"expected {kind}, got {tok.text or tok.kind!r} at position {tok.pos}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        return self._advance()

    def parse_single_query(self) -> _SelectStmt:
        first = self._peek()
        if first.kind == "EOF":
            raise InvariantError("empty SQL query", code=SQL_UNSUPPORTED_SYNTAX)
        if first.kind == "IDENT" and not first.quoted:
            upper = first.text.upper()
            if upper in _FORBIDDEN_LEADING_KEYWORDS:
                raise InvariantError(
                    f"read-only SQL shell forbids {upper} statements",
                    code=SQL_WRITE_FORBIDDEN,
                )
            if upper not in ("SELECT", "WITH"):
                raise InvariantError(
                    f"unsupported SQL statement starting with {upper!r}; only read-only SELECT is allowed",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
        else:
            raise InvariantError(
                f"SQL query must start with SELECT or WITH, got {first.text!r}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )

        stmt = self._parse_query_body(allow_with=True)

        # Optional single trailing semicolon; anything after it is forbidden.
        if self._peek().kind == "SEMI":
            self._advance()
            if self._peek().kind != "EOF":
                raise InvariantError(
                    "multiple SQL statements are forbidden in read-only semantic SQL shell",
                    code=SQL_MULTI_STATEMENT_FORBIDDEN,
                )
        elif self._peek().kind != "EOF":
            tok = self._peek()
            if tok.kind == "IDENT" and not tok.quoted and tok.text.upper() in ("FOR",):
                raise InvariantError(
                    "row locking clauses (FOR UPDATE / FOR SHARE) are forbidden in read-only SQL shell",
                    code=SQL_WRITE_FORBIDDEN,
                )
            raise InvariantError(
                f"unexpected trailing token {tok.text!r} at position {tok.pos}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        return stmt

    def _parse_query_body(self, *, allow_with: bool) -> _SelectStmt:
        ctes: list[tuple[str, _SelectStmt]] = []
        if allow_with and self._match_kw("WITH"):
            if self._is_kw("RECURSIVE"):
                raise InvariantError(
                    "WITH RECURSIVE CTEs are not permitted in read-only semantic SQL shell",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            while True:
                cte_name = self._parse_identifier()
                self._expect_kw("AS")
                self._expect_kind("LPAREN")
                cte_stmt = self._parse_query_body(allow_with=False)
                self._expect_kind("RPAREN")
                ctes.append((cte_name, cte_stmt))
                if self._peek().kind == "COMMA":
                    self._advance()
                    continue
                break

        self._expect_kw("SELECT")
        distinct = self._match_kw("DISTINCT")
        select_items = self._parse_select_list()

        if self._is_kw("INTO"):
            raise InvariantError(
                "SELECT INTO is forbidden in read-only SQL shell",
                code=SQL_WRITE_FORBIDDEN,
            )

        from_table: _TableRef | None = None
        joins: list[_JoinClause] = []
        if self._match_kw("FROM"):
            from_table = self._parse_table_ref()
            while True:
                if self._peek().kind == "COMMA":
                    self._advance()
                    rhs = self._parse_table_ref()
                    joins.append(_JoinClause("CROSS", rhs, None))
                    continue
                join_type = self._try_parse_join_keyword()
                if join_type is None:
                    break
                rhs = self._parse_table_ref()
                on_expr: _Expr | None = None
                if join_type == "CROSS":
                    if self._is_kw("ON"):
                        raise InvariantError(
                            "CROSS JOIN cannot have an ON clause",
                            code=SQL_UNSUPPORTED_SYNTAX,
                        )
                else:
                    self._expect_kw("ON")
                    on_expr = self._parse_expr()
                joins.append(_JoinClause(join_type, rhs, on_expr))

        where_expr: _Expr | None = None
        if self._match_kw("WHERE"):
            where_expr = self._parse_expr()

        group_by: list[_Expr] = []
        if self._match_kw("GROUP"):
            self._expect_kw("BY")
            group_by.append(self._parse_expr())
            while self._peek().kind == "COMMA":
                self._advance()
                group_by.append(self._parse_expr())

        having_expr: _Expr | None = None
        if self._match_kw("HAVING"):
            having_expr = self._parse_expr()

        order_by: list[_OrderItem] = []
        if self._match_kw("ORDER"):
            self._expect_kw("BY")
            while True:
                expr = self._parse_expr()
                direction = "ASC"
                if self._match_kw("ASC"):
                    direction = "ASC"
                elif self._match_kw("DESC"):
                    direction = "DESC"
                nulls_order: str | None = None
                if self._match_kw("NULLS"):
                    if self._match_kw("FIRST"):
                        nulls_order = "FIRST"
                    elif self._match_kw("LAST"):
                        nulls_order = "LAST"
                    else:
                        raise InvariantError(
                            "expected FIRST or LAST after NULLS",
                            code=SQL_UNSUPPORTED_SYNTAX,
                        )
                order_by.append(_OrderItem(expr, direction, nulls_order))
                if self._peek().kind == "COMMA":
                    self._advance()
                    continue
                break

        limit: int | None = None
        offset = 0
        if self._match_kw("LIMIT"):
            lim_tok = self._expect_kind("NUMBER")
            if not isinstance(lim_tok.value, int) or lim_tok.value < 0:
                raise InvariantError(
                    "LIMIT requires a non-negative integer",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            limit = lim_tok.value

        if self._match_kw("OFFSET"):
            off_tok = self._expect_kind("NUMBER")
            if not isinstance(off_tok.value, int) or off_tok.value < 0:
                raise InvariantError(
                    "OFFSET requires a non-negative integer",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            offset = off_tok.value

        if self._is_kw("FOR"):
            raise InvariantError(
                "row locking clauses (FOR UPDATE / FOR SHARE) are forbidden in read-only SQL shell",
                code=SQL_WRITE_FORBIDDEN,
            )

        return _SelectStmt(
            ctes=tuple(ctes),
            distinct=distinct,
            select_items=tuple(select_items),
            from_table=from_table,
            joins=tuple(joins),
            where_expr=where_expr,
            group_by=tuple(group_by),
            having_expr=having_expr,
            order_by=tuple(order_by),
            limit=limit,
            offset=offset,
        )

    def _parse_identifier(self) -> str:
        tok = self._peek()
        if tok.kind != "IDENT":
            raise InvariantError(
                f"expected identifier, got {tok.text or tok.kind!r} at position {tok.pos}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        self._advance()
        return str(tok.value)

    def _parse_select_list(self) -> list[_SelectItem]:
        items: list[_SelectItem] = []
        while True:
            if self._peek().kind == "STAR":
                self._advance()
                items.append(_SelectItem(expr=None, alias=None, star_qualifier=None, is_star=True))
            elif (
                self._peek().kind == "IDENT"
                and self._peek(1).kind == "DOT"
                and self._peek(2).kind == "STAR"
            ):
                qual = str(self._advance().value)
                self._advance()  # .
                self._advance()  # *
                items.append(_SelectItem(expr=None, alias=None, star_qualifier=qual, is_star=True))
            else:
                expr = self._parse_expr()
                alias: str | None = None
                if self._match_kw("AS"):
                    alias = self._parse_identifier()
                elif (
                    self._peek().kind == "IDENT"
                    and (
                        self._peek().quoted
                        or self._peek().text.upper() not in _CLAUSE_BREAK_KEYWORDS
                    )
                ):
                    alias = self._parse_identifier()
                items.append(_SelectItem(expr=expr, alias=alias, is_star=False))

            if self._peek().kind == "COMMA":
                self._advance()
                continue
            break
        return items

    def _parse_table_ref(self) -> _TableRef:
        first = self._parse_identifier()
        schema_name: str | None = None
        table_name = first
        if self._peek().kind == "DOT":
            self._advance()
            schema_name = first
            table_name = self._parse_identifier()

        alias = table_name
        if self._match_kw("AS"):
            alias = self._parse_identifier()
        elif (
            self._peek().kind == "IDENT"
            and (
                self._peek().quoted
                or self._peek().text.upper() not in _CLAUSE_BREAK_KEYWORDS
            )
        ):
            alias = self._parse_identifier()
        return _TableRef(table_name=table_name, schema_name=schema_name, alias=alias)

    def _try_parse_join_keyword(self) -> str | None:
        if self._match_kw("JOIN"):
            return "INNER"
        if self._match_kw("INNER"):
            self._expect_kw("JOIN")
            return "INNER"
        if self._match_kw("LEFT"):
            self._match_kw("OUTER")
            self._expect_kw("JOIN")
            return "LEFT"
        if self._match_kw("RIGHT"):
            self._match_kw("OUTER")
            self._expect_kw("JOIN")
            return "RIGHT"
        if self._match_kw("CROSS"):
            self._expect_kw("JOIN")
            return "CROSS"
        if self._is_kw("FULL") or self._is_kw("NATURAL"):
            raise InvariantError(
                f"{self._peek().text.upper()} JOIN is not supported; use INNER, LEFT, RIGHT, or CROSS JOIN",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        return None

    # -- Expression precedence climbing ------------------------------------
    def _parse_expr(self) -> _Expr:
        return self._parse_or()

    def _parse_or(self) -> _Expr:
        left = self._parse_and()
        while self._match_kw("OR"):
            right = self._parse_and()
            left = _BinaryOp("OR", left, right)
        return left

    def _parse_and(self) -> _Expr:
        left = self._parse_not()
        while self._match_kw("AND"):
            right = self._parse_not()
            left = _BinaryOp("AND", left, right)
        return left

    def _parse_not(self) -> _Expr:
        if self._match_kw("NOT"):
            return _UnaryOp("NOT", self._parse_not())
        return self._parse_comparison()

    def _parse_comparison(self) -> _Expr:
        left = self._parse_additive()

        # IS [NOT] NULL
        if self._match_kw("IS"):
            neg = self._match_kw("NOT")
            self._expect_kw("NULL")
            return _IsNullExpr(left, negated=neg)

        # [NOT] IN / BETWEEN / LIKE / ILIKE
        neg_prefix = False
        if self._is_kw("NOT") and (
            self._is_kw("IN", 1)
            or self._is_kw("BETWEEN", 1)
            or self._is_kw("LIKE", 1)
            or self._is_kw("ILIKE", 1)
        ):
            self._advance()
            neg_prefix = True

        if self._match_kw("IN"):
            self._expect_kind("LPAREN")
            if self._is_kw("SELECT"):
                raise InvariantError(
                    "correlated/nested SELECT subqueries inside IN (...) are not supported; use JOIN or WITH CTE",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            vals: list[_Expr] = [self._parse_expr()]
            while self._peek().kind == "COMMA":
                self._advance()
                vals.append(self._parse_expr())
            self._expect_kind("RPAREN")
            return _InExpr(left, tuple(vals), negated=neg_prefix)

        if self._match_kw("BETWEEN"):
            low = self._parse_additive()
            self._expect_kw("AND")
            high = self._parse_additive()
            return _BetweenExpr(left, low, high, negated=neg_prefix)

        if self._match_kw("LIKE"):
            pat = self._parse_additive()
            return _LikeExpr(left, pat, negated=neg_prefix, case_insensitive=False)

        if self._match_kw("ILIKE"):
            pat = self._parse_additive()
            return _LikeExpr(left, pat, negated=neg_prefix, case_insensitive=True)

        if neg_prefix:
            raise InvariantError(
                "unexpected NOT in comparison",
                code=SQL_UNSUPPORTED_SYNTAX,
            )

        tok = self._peek()
        if tok.kind == "OP" and tok.value in ("=", "!=", "<>", "<", "<=", ">", ">="):
            op = self._advance().value
            right = self._parse_additive()
            return _BinaryOp(op, left, right)

        return left

    def _parse_additive(self) -> _Expr:
        left = self._parse_multiplicative()
        while self._peek().kind == "OP" and self._peek().value in ("+", "-", "||"):
            op = self._advance().value
            right = self._parse_multiplicative()
            left = _BinaryOp(op, left, right)
        return left

    def _parse_multiplicative(self) -> _Expr:
        left = self._parse_unary()
        while (
            (self._peek().kind == "STAR")
            or (self._peek().kind == "OP" and self._peek().value in ("/", "%"))
        ):
            tok = self._advance()
            op = "*" if tok.kind == "STAR" else str(tok.value)
            right = self._parse_unary()
            left = _BinaryOp(op, left, right)
        return left

    def _parse_unary(self) -> _Expr:
        if self._peek().kind == "OP" and self._peek().value in ("+", "-"):
            op = str(self._advance().value)
            return _UnaryOp(op, self._parse_unary())
        return self._parse_primary()

    def _parse_primary(self) -> _Expr:
        tok = self._peek()

        if tok.kind == "NUMBER":
            self._advance()
            return _Literal(tok.value)

        if tok.kind == "STRING":
            self._advance()
            return _Literal(tok.value)

        if tok.kind == "LPAREN":
            self._advance()
            if self._is_kw("SELECT"):
                raise InvariantError(
                    "scalar/inline SELECT subqueries are not supported; lift them into a WITH CTE",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            expr = self._parse_expr()
            self._expect_kind("RPAREN")
            return expr

        if tok.kind == "IDENT" and not tok.quoted:
            upper = tok.text.upper()
            if upper == "NULL":
                self._advance()
                return _Literal(None)
            if upper == "TRUE":
                self._advance()
                return _Literal(True)
            if upper == "FALSE":
                self._advance()
                return _Literal(False)
            if upper == "CASE":
                return self._parse_case()
            if upper == "CAST" and self._peek(1).kind == "LPAREN":
                return self._parse_cast()
            if upper in _AGGREGATE_FUNCS and self._peek(1).kind == "LPAREN":
                return self._parse_aggregate()
            if self._peek(1).kind == "LPAREN":
                return self._parse_scalar_func()

        if tok.kind == "IDENT":
            first = str(self._advance().value)
            if self._peek().kind == "DOT":
                self._advance()
                col = self._parse_identifier()
                return _ColumnRef(qualifier=first, name=col)
            return _ColumnRef(qualifier=None, name=first)

        raise InvariantError(
            f"unexpected token {tok.text or tok.kind!r} in expression at position {tok.pos}",
            code=SQL_UNSUPPORTED_SYNTAX,
        )

    def _parse_case(self) -> _CaseExpr:
        self._expect_kw("CASE")
        base: _Expr | None = None
        if not self._is_kw("WHEN"):
            base = self._parse_expr()
        branches: list[tuple[_Expr, _Expr]] = []
        while self._match_kw("WHEN"):
            cond = self._parse_expr()
            self._expect_kw("THEN")
            res = self._parse_expr()
            branches.append((cond, res))
        if not branches:
            raise InvariantError(
                "CASE expression requires at least one WHEN ... THEN ... branch",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        else_expr: _Expr | None = None
        if self._match_kw("ELSE"):
            else_expr = self._parse_expr()
        self._expect_kw("END")
        return _CaseExpr(base=base, branches=tuple(branches), else_expr=else_expr)

    def _parse_cast(self) -> _CastExpr:
        self._expect_kw("CAST")
        self._expect_kind("LPAREN")
        expr = self._parse_expr()
        self._expect_kw("AS")
        target = self._parse_identifier().upper()
        if target not in _CAST_TARGETS:
            raise InvariantError(
                f"unsupported CAST target type {target!r}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        # Optional length spec like VARCHAR(64)
        if self._peek().kind == "LPAREN":
            self._advance()
            while self._peek().kind != "RPAREN" and self._peek().kind != "EOF":
                self._advance()
            self._expect_kind("RPAREN")
        self._expect_kind("RPAREN")
        return _CastExpr(expr=expr, target_type=target)

    def _parse_aggregate(self) -> _AggregateCall:
        func = self._advance().text.upper()
        self._expect_kind("LPAREN")

        # COUNT(*)
        if func == "COUNT" and self._peek().kind == "STAR":
            self._advance()
            by_target: str | None = None
            if self._match_kw("BY"):
                by_target = self._parse_identifier()
            self._expect_kind("RPAREN")
            return _AggregateCall(func=func, arg=None, distinct=False, by_target=by_target)

        # COUNT(BY target)
        if func == "COUNT" and self._match_kw("BY"):
            by_target = self._parse_identifier()
            self._expect_kind("RPAREN")
            return _AggregateCall(func=func, arg=None, distinct=False, by_target=by_target)

        distinct = self._match_kw("DISTINCT")
        arg = self._parse_expr()
        by_target = None
        if self._match_kw("BY"):
            by_target = self._parse_identifier()
        self._expect_kind("RPAREN")

        if self._is_kw("OVER"):
            raise InvariantError(
                "window functions (OVER ...) are not supported in this SQL subset",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        return _AggregateCall(func=func, arg=arg, distinct=distinct, by_target=by_target)

    def _parse_scalar_func(self) -> _FuncCall:
        name = self._advance().text.upper()
        if name not in _SCALAR_FUNCS:
            raise InvariantError(
                f"unsupported SQL function {name!r}",
                code=SQL_UNSUPPORTED_SYNTAX,
            )
        self._expect_kind("LPAREN")
        args: list[_Expr] = []
        if self._peek().kind != "RPAREN":
            args.append(self._parse_expr())
            while self._peek().kind == "COMMA":
                self._advance()
                args.append(self._parse_expr())
        self._expect_kind("RPAREN")
        return _FuncCall(name=name, args=tuple(args))


# ---------------------------------------------------------------------------
# Semantic planning, binding, masking side-channel gate, and execution
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class _BoundSource:
    alias: str
    kind: str  # "object_type" or "cte"
    canonical_name: str  # ObjectType.__name__ or CTE name
    model_cls: type[ObjectType] | None
    pk_field: str | None
    fields: tuple[str, ...]
    field_lookup: Mapping[str, str]  # exact + lower -> canonical field name
    masked_fields: frozenset[str]  # fields masked for the current actor


@dataclass(frozen=True)
class _Row:
    values: dict[str, dict[str, Any]]  # alias -> {field: value}
    identities: dict[str, tuple[str, str] | None]  # alias -> (canonical_type, pk) | None


@dataclass
class _VirtualTable:
    name: str
    columns: tuple[str, ...]
    rows: list[dict[str, Any]]
    masked_columns: frozenset[str]


def _active_masked_fields(
    cls: type[ObjectType],
    actor: Actor,
    *,
    masked_fields: Mapping[str, Sequence[str]] | None = None,
) -> frozenset[str]:
    if actor.role == "system":
        return frozenset()
    masked = masked_fields if masked_fields is not None else (getattr(cls, "__masked_fields__", None) or {})
    return frozenset(
        fname
        for fname, allowed_roles in masked.items()
        if fname in cls.model_fields and actor.role not in allowed_roles
    )


def _check_not_internal_table(schema_name: str | None, table_name: str) -> None:
    candidates = [table_name.lower()]
    if schema_name:
        candidates.append(schema_name.lower())
    for cand in candidates:
        if (
            cand in _FORBIDDEN_INTERNAL_TABLES
            or cand.startswith("pg_")
            or cand.startswith("sqlite_")
        ):
            raise InvariantError(
                f"direct access to internal/system table {table_name!r} is forbidden; "
                "query registered ontology object types instead",
                code=SQL_INTERNAL_TABLE_FORBIDDEN,
            )


def _resolve_object_type_name(spec: OntologySpec, raw_name: str) -> str:
    if raw_name in spec.object_types:
        return raw_name
    low = raw_name.lower()
    matches = [name for name in spec.object_types if name.lower() == low]
    if len(matches) == 1:
        return matches[0]
    raise InvariantError(
        f"unknown ontology object type {raw_name!r}; available: {sorted(spec.object_types)}",
        code=SQL_UNKNOWN_OBJECT_TYPE,
    )


def _build_field_lookup(fields: Sequence[str]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    lower_counts: dict[str, int] = {}
    for f in fields:
        lookup[f] = f
        fl = f.lower()
        lower_counts[fl] = lower_counts.get(fl, 0) + 1
    for f in fields:
        fl = f.lower()
        if lower_counts[fl] == 1 and fl not in lookup:
            lookup[fl] = f
    return lookup


def _resolve_alias(
    sources_by_alias: Mapping[str, _BoundSource],
    qualifier: str,
) -> _BoundSource:
    if qualifier in sources_by_alias:
        return sources_by_alias[qualifier]
    qlow = qualifier.lower()
    alias_hits = [s for k, s in sources_by_alias.items() if k.lower() == qlow]
    if len(alias_hits) == 1:
        return alias_hits[0]
    type_hits = [s for s in sources_by_alias.values() if s.canonical_name.lower() == qlow]
    if len(type_hits) == 1:
        return type_hits[0]
    raise InvariantError(
        f"unknown or ambiguous table alias {qualifier!r}",
        code=SQL_UNKNOWN_FIELD,
    )


def _resolve_column(
    ref: _ColumnRef,
    sources_by_alias: Mapping[str, _BoundSource],
) -> tuple[_BoundSource, str]:
    if ref.qualifier is not None:
        src = _resolve_alias(sources_by_alias, ref.qualifier)
        resolved = src.field_lookup.get(ref.name) or src.field_lookup.get(ref.name.lower())
        if resolved is None:
            raise InvariantError(
                f"unknown field {ref.name!r} on {src.canonical_name} (alias {src.alias!r})",
                code=SQL_UNKNOWN_FIELD,
            )
        return src, resolved

    hits: list[tuple[_BoundSource, str]] = []
    for src in sources_by_alias.values():
        resolved = src.field_lookup.get(ref.name) or src.field_lookup.get(ref.name.lower())
        if resolved is not None:
            hits.append((src, resolved))
    if not hits:
        raise InvariantError(
            f"unknown field {ref.name!r}",
            code=SQL_UNKNOWN_FIELD,
        )
    if len(hits) > 1:
        aliases = [h[0].alias for h in hits]
        raise InvariantError(
            f"ambiguous field {ref.name!r} matches multiple tables: {aliases}; qualify with alias.{ref.name}",
            code=SQL_AMBIGUOUS_FIELD,
        )
    return hits[0]


def _resolve_dedup_target(
    by_target: str,
    sources_by_alias: Mapping[str, _BoundSource],
) -> _BoundSource:
    # 1. Exact alias match
    if by_target in sources_by_alias:
        src = sources_by_alias[by_target]
    else:
        blow = by_target.lower()
        alias_hits = [s for k, s in sources_by_alias.items() if k.lower() == blow]
        if len(alias_hits) == 1:
            src = alias_hits[0]
        else:
            type_hits = [
                s for s in sources_by_alias.values() if s.canonical_name.lower() == blow
            ]
            if len(type_hits) == 1:
                src = type_hits[0]
            elif len(type_hits) > 1:
                raise InvariantError(
                    f"deduplication grain BY {by_target!r} is ambiguous (multiple aliases); "
                    "specify the table alias instead",
                    code=SQL_INVALID_DEDUP_GRAIN,
                )
            else:
                raise InvariantError(
                    f"unknown deduplication grain BY {by_target!r}",
                    code=SQL_INVALID_DEDUP_GRAIN,
                )
    if src.kind != "object_type" or src.pk_field is None:
        raise InvariantError(
            f"deduplication grain BY {by_target!r} must target a registered ontology ObjectType, not a CTE",
            code=SQL_INVALID_DEDUP_GRAIN,
        )
    return src


def _iter_expr_nodes(expr: _Expr) -> list[_Expr]:
    nodes: list[_Expr] = [expr]
    if isinstance(expr, _UnaryOp):
        nodes.extend(_iter_expr_nodes(expr.operand))
    elif isinstance(expr, _BinaryOp):
        nodes.extend(_iter_expr_nodes(expr.left))
        nodes.extend(_iter_expr_nodes(expr.right))
    elif isinstance(expr, _IsNullExpr):
        nodes.extend(_iter_expr_nodes(expr.expr))
    elif isinstance(expr, _InExpr):
        nodes.extend(_iter_expr_nodes(expr.expr))
        for v in expr.values:
            nodes.extend(_iter_expr_nodes(v))
    elif isinstance(expr, _BetweenExpr):
        nodes.extend(_iter_expr_nodes(expr.expr))
        nodes.extend(_iter_expr_nodes(expr.low))
        nodes.extend(_iter_expr_nodes(expr.high))
    elif isinstance(expr, _LikeExpr):
        nodes.extend(_iter_expr_nodes(expr.expr))
        nodes.extend(_iter_expr_nodes(expr.pattern))
    elif isinstance(expr, _CaseExpr):
        if expr.base is not None:
            nodes.extend(_iter_expr_nodes(expr.base))
        for cond, res in expr.branches:
            nodes.extend(_iter_expr_nodes(cond))
            nodes.extend(_iter_expr_nodes(res))
        if expr.else_expr is not None:
            nodes.extend(_iter_expr_nodes(expr.else_expr))
    elif isinstance(expr, _CastExpr):
        nodes.extend(_iter_expr_nodes(expr.expr))
    elif isinstance(expr, _FuncCall):
        for a in expr.args:
            nodes.extend(_iter_expr_nodes(a))
    elif isinstance(expr, _AggregateCall):
        if expr.arg is not None:
            nodes.extend(_iter_expr_nodes(expr.arg))
    return nodes


def _contains_aggregate(expr: _Expr) -> bool:
    return any(isinstance(n, _AggregateCall) for n in _iter_expr_nodes(expr))


def _assert_no_nested_aggregate(expr: _Expr) -> None:
    for node in _iter_expr_nodes(expr):
        if isinstance(node, _AggregateCall) and node.arg is not None:
            if _contains_aggregate(node.arg):
                raise InvariantError(
                    "nested aggregate functions are not allowed",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )


def _assert_no_masked_refs(
    expr: _Expr,
    sources_by_alias: Mapping[str, _BoundSource],
    *,
    clause: str,
) -> None:
    """Hard-block any reference to an actor-masked column outside direct SELECT projection."""
    if isinstance(expr, _FuncCall) and expr.name == "LINKED":
        return
    if isinstance(expr, _ColumnRef):
        src, fname = _resolve_column(expr, sources_by_alias)
        if fname in src.masked_fields:
            raise InvariantError(
                f"masked column {src.canonical_name}.{fname} cannot be used in {clause} "
                "(masked_fields ⊥ SQL predicates/aggregates/ordering side-channel gate)",
                code=SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
            )
        return
    if isinstance(expr, _UnaryOp):
        _assert_no_masked_refs(expr.operand, sources_by_alias, clause=clause)
    elif isinstance(expr, _BinaryOp):
        _assert_no_masked_refs(expr.left, sources_by_alias, clause=clause)
        _assert_no_masked_refs(expr.right, sources_by_alias, clause=clause)
    elif isinstance(expr, _IsNullExpr):
        _assert_no_masked_refs(expr.expr, sources_by_alias, clause=clause)
    elif isinstance(expr, _InExpr):
        _assert_no_masked_refs(expr.expr, sources_by_alias, clause=clause)
        for v in expr.values:
            _assert_no_masked_refs(v, sources_by_alias, clause=clause)
    elif isinstance(expr, _BetweenExpr):
        _assert_no_masked_refs(expr.expr, sources_by_alias, clause=clause)
        _assert_no_masked_refs(expr.low, sources_by_alias, clause=clause)
        _assert_no_masked_refs(expr.high, sources_by_alias, clause=clause)
    elif isinstance(expr, _LikeExpr):
        _assert_no_masked_refs(expr.expr, sources_by_alias, clause=clause)
        _assert_no_masked_refs(expr.pattern, sources_by_alias, clause=clause)
    elif isinstance(expr, _CaseExpr):
        if expr.base is not None:
            _assert_no_masked_refs(expr.base, sources_by_alias, clause=clause)
        for cond, res in expr.branches:
            _assert_no_masked_refs(cond, sources_by_alias, clause=clause)
            _assert_no_masked_refs(res, sources_by_alias, clause=clause)
        if expr.else_expr is not None:
            _assert_no_masked_refs(expr.else_expr, sources_by_alias, clause=clause)
    elif isinstance(expr, _CastExpr):
        _assert_no_masked_refs(expr.expr, sources_by_alias, clause=clause)
    elif isinstance(expr, _FuncCall):
        for a in expr.args:
            _assert_no_masked_refs(a, sources_by_alias, clause=clause)
    elif isinstance(expr, _AggregateCall):
        if expr.arg is not None:
            _assert_no_masked_refs(expr.arg, sources_by_alias, clause=clause)


def _validate_linked_call(
    call: _FuncCall,
    sources_by_alias: Mapping[str, _BoundSource],
) -> None:
    if len(call.args) != 3:
        raise InvariantError(
            "LINKED(source_alias, 'link_type', target_alias) requires exactly 3 arguments",
            code=SQL_UNSUPPORTED_SYNTAX,
        )
    a0, a1, a2 = call.args
    if not isinstance(a0, _ColumnRef) or a0.qualifier is not None:
        raise InvariantError(
            "first argument of LINKED(...) must be a table alias identifier",
            code=SQL_UNSUPPORTED_SYNTAX,
        )
    if not isinstance(a1, _Literal) or not isinstance(a1.value, str):
        raise InvariantError(
            "second argument of LINKED(...) must be a string literal link_type",
            code=SQL_UNSUPPORTED_SYNTAX,
        )
    if not isinstance(a2, _ColumnRef) or a2.qualifier is not None:
        raise InvariantError(
            "third argument of LINKED(...) must be a table alias identifier",
            code=SQL_UNSUPPORTED_SYNTAX,
        )
    src_a = _resolve_alias(sources_by_alias, a0.name)
    src_b = _resolve_alias(sources_by_alias, a2.name)
    if src_a.kind != "object_type" or src_b.kind != "object_type":
        raise InvariantError(
            "LINKED(...) endpoints must be ontology ObjectType aliases",
            code=SQL_UNSUPPORTED_SYNTAX,
        )


def _extract_top_level_and_conjuncts(expr: _Expr | None) -> list[_Expr]:
    if expr is None:
        return []
    if isinstance(expr, _BinaryOp) and expr.op == "AND":
        return _extract_top_level_and_conjuncts(expr.left) + _extract_top_level_and_conjuncts(
            expr.right
        )
    return [expr]


def _extract_safe_pushdown_by_alias(
    stmt: _SelectStmt,
    sources_by_alias: Mapping[str, _BoundSource],
    *,
    spec: OntologySpec,
) -> dict[str, dict[str, Any]]:
    """Extract provably safe ``col = literal`` equality predicates per alias.

    Only top-level ``AND`` conjuncts in ``WHERE`` on non-null-producing tables
    are considered, and every predicate passes through ``safe_pushdown_filters``
    to preserve ``masked_fields ⊥ pushdown``.
    """
    if stmt.where_expr is None or stmt.from_table is None:
        return {}

    # Any RIGHT JOIN can null-pad earlier tables; keep pushdown strictly sound.
    has_right_join = any(j.join_type == "RIGHT" for j in stmt.joins)
    pushable_aliases: set[str] = set()
    if not has_right_join:
        pushable_aliases.add(stmt.from_table.alias)
        for j in stmt.joins:
            if j.join_type == "INNER":
                pushable_aliases.add(j.table.alias)

    raw_by_alias: dict[str, dict[str, Any]] = {}
    for conj in _extract_top_level_and_conjuncts(stmt.where_expr):
        if not isinstance(conj, _BinaryOp) or conj.op != "=":
            continue
        col_node: _ColumnRef | None = None
        lit_node: _Literal | None = None
        if isinstance(conj.left, _ColumnRef) and isinstance(conj.right, _Literal):
            col_node, lit_node = conj.left, conj.right
        elif isinstance(conj.right, _ColumnRef) and isinstance(conj.left, _Literal):
            col_node, lit_node = conj.right, conj.left
        else:
            continue
        if lit_node.value is None:
            continue
        src, fname = _resolve_column(col_node, sources_by_alias)
        if src.alias not in pushable_aliases or src.model_cls is None:
            continue
        if fname in src.masked_fields:
            continue
        bucket = raw_by_alias.setdefault(src.alias, {})
        # If contradictory literals exist on same column, let full WHERE handle empty result safely.
        if fname in bucket and bucket[fname] != lit_node.value:
            continue
        bucket[fname] = lit_node.value

    safe_map: dict[str, dict[str, Any]] = {}
    for alias, cand in raw_by_alias.items():
        src = sources_by_alias[alias]
        assert src.model_cls is not None
        filtered = safe_pushdown_filters(
            src.model_cls,
            cand,
            masked_fields=spec.get_object_type_def(src.canonical_name).masked_fields,
        )
        if filtered:
            safe_map[alias] = filtered
    return safe_map


# ---------------------------------------------------------------------------
# Runtime scalar / aggregate / SQL three-valued logic evaluators
# ---------------------------------------------------------------------------
def _sql_like_match(text: str, pattern: str, *, case_insensitive: bool) -> bool:
    regex_parts: list[str] = ["^"]
    for ch in pattern:
        if ch == "%":
            regex_parts.append(".*")
        elif ch == "_":
            regex_parts.append(".")
        else:
            regex_parts.append(re.escape(ch))
    regex_parts.append("$")
    flags = re.DOTALL | (re.IGNORECASE if case_insensitive else 0)
    return re.match("".join(regex_parts), text, flags=flags) is not None


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _sql_compare(op: str, lv: Any, rv: Any) -> bool | None:
    if lv is None or rv is None:
        return None
    # Allow numeric int/float cross-comparison; keep bool distinct
    if _is_number(lv) and _is_number(rv):
        a: Any = float(lv)
        b: Any = float(rv)
    else:
        a, b = lv, rv
    try:
        if op == "=":
            return bool(a == b)
        if op in ("!=", "<>"):
            return bool(a != b)
        if op == "<":
            return bool(a < b)
        if op == "<=":
            return bool(a <= b)
        if op == ">":
            return bool(a > b)
        if op == ">=":
            return bool(a >= b)
    except TypeError:
        if op == "=":
            return False
        if op in ("!=", "<>"):
            return True
        raise InvariantError(
            f"cannot compare values of incompatible types ({type(lv).__name__} {op} {type(rv).__name__})",
            code=SQL_UNSUPPORTED_SYNTAX,
        )
    raise InvariantError(f"unsupported operator {op!r}", code=SQL_UNSUPPORTED_SYNTAX)


def _sql_truthy(val: Any) -> bool:
    return bool(val is True)


def _hashable_key(val: Any) -> Any:
    if val is None or isinstance(val, (bool, int, float, str)):
        return (type(val).__name__ if isinstance(val, bool) else "num" if _is_number(val) else type(val).__name__, val)
    return ("json", json.dumps(val, ensure_ascii=False, sort_keys=True, default=str))


def _sort_value_key(val: Any) -> tuple[int, Any]:
    if isinstance(val, bool):
        return (0, int(val))
    if _is_number(val):
        return (1, float(val))
    if isinstance(val, str):
        return (2, val)
    return (3, str(val))


def _default_output_name(expr: _Expr, index: int) -> str:
    if isinstance(expr, _ColumnRef):
        return expr.name
    if isinstance(expr, _AggregateCall):
        fn = expr.func.lower()
        if expr.arg is None:
            if expr.by_target:
                return f"{fn}_by_{expr.by_target}"
            return f"{fn}_all"
        if isinstance(expr.arg, _ColumnRef):
            suffix = f"_by_{expr.by_target}" if expr.by_target else ""
            return f"{fn}_{expr.arg.name}{suffix}"
        return f"{fn}_{index}"
    return f"col_{index}"


# ---------------------------------------------------------------------------
# Main Semantic SQL Shell
# ---------------------------------------------------------------------------
class OntologySqlShell:
    """Read-only ANSI SQL semantic query shell bound to an ``OntologyRuntime``."""

    def __init__(
        self,
        runtime: OntologyRuntime,
        *,
        max_rows: int = 1000,
        max_intermediate_rows: int = 200_000,
    ) -> None:
        self.runtime = runtime
        self.max_rows = max(1, int(max_rows))
        self.max_intermediate_rows = max(100, int(max_intermediate_rows))

    def describe_schema(
        self,
        actor: Actor,
        *,
        view: str | ScopedViewSpec | None = None,
        view_tags: Sequence[str] | None = None,
        enforce_view_scope: bool = True,
    ) -> dict[str, Any]:
        """Return an LLM-ready read-only SQL table/column catalog for ``actor``."""
        return describe_sql_schema(
            self.runtime.spec,
            actor=actor,
            view=view,
            view_tags=view_tags,
            enforce_view_scope=enforce_view_scope,
        )

    def query(
        self,
        sql: str,
        actor: Actor,
        *,
        view: str | ScopedViewSpec | None = None,
        view_tags: Sequence[str] | None = None,
        enforce_view_scope: bool = True,
        max_rows: int | None = None,
    ) -> SqlQueryResult:
        """Parse, authorize, execute, and return a read-only semantic SQL query."""
        if not isinstance(sql, str) or not sql.strip():
            raise InvariantError("SQL query must be a non-empty string", code=SQL_UNSUPPORTED_SYNTAX)

        tokens = _tokenize(sql)
        stmt = _Parser(tokens).parse_single_query()

        allowed_types: set[str] | None = None
        if (view is not None or view_tags is not None) and enforce_view_scope:
            scoped = resolve_scoped_names(
                self.runtime.spec,
                actor=actor,
                view=view,
                view_tags=view_tags,
                public_only=True,
            )
            allowed_types = set(scoped["object_types"])

        row_cap = self.max_rows if max_rows is None else max(1, min(int(max_rows), self.max_rows))

        telemetry: dict[str, Any] = {
            "referenced_object_types": [],
            "masked_columns_applied": [],
            "deduplicated_aggregates": [],
            "pushdown_predicates": {},
        }
        ctes: dict[str, _VirtualTable] = {}
        for cte_name, cte_stmt in stmt.ctes:
            vtab = self._execute_stmt(
                cte_stmt,
                actor=actor,
                allowed_types=allowed_types,
                ctes=ctes,
                telemetry=telemetry,
                row_cap=self.max_intermediate_rows,
            )[0]
            ctes[cte_name] = _VirtualTable(
                name=cte_name,
                columns=vtab.columns,
                rows=vtab.rows,
                masked_columns=vtab.masked_columns,
            )

        final_table, truncated, plan = self._execute_stmt(
            stmt,
            actor=actor,
            allowed_types=allowed_types,
            ctes=ctes,
            telemetry=telemetry,
            row_cap=row_cap,
        )

        # Deduplicate telemetry deterministically while preserving order
        ref_types = list(dict.fromkeys(telemetry["referenced_object_types"]))
        masked_applied = list(dict.fromkeys(telemetry["masked_columns_applied"]))
        seen_dedup: set[tuple[str, str, str, str]] = set()
        dedup_aggs: list[dict[str, str]] = []
        for entry in telemetry["deduplicated_aggregates"]:
            dkey = (
                entry["function"],
                entry["by_target"],
                entry["resolved_alias"],
                entry["object_type"],
            )
            if dkey not in seen_dedup:
                seen_dedup.add(dkey)
                dedup_aggs.append(entry)
        pushdowns = dict(telemetry["pushdown_predicates"])

        return SqlQueryResult(
            columns=list(final_table.columns),
            rows=final_table.rows,
            row_count=len(final_table.rows),
            truncated=truncated,
            referenced_object_types=ref_types,
            masked_columns_applied=masked_applied,
            deduplicated_aggregates=dedup_aggs,
            pushdown_predicates=pushdowns,
            compiled_plan=plan,
        )

    # -- Core statement execution ------------------------------------------
    def _execute_stmt(
        self,
        stmt: _SelectStmt,
        *,
        actor: Actor,
        allowed_types: set[str] | None,
        ctes: Mapping[str, _VirtualTable],
        telemetry: dict[str, Any],
        row_cap: int,
    ) -> tuple[_VirtualTable, bool, dict[str, Any]]:
        sources_by_alias: dict[str, _BoundSource] = {}
        table_refs: list[_TableRef] = []
        if stmt.from_table is not None:
            table_refs.append(stmt.from_table)
            for j in stmt.joins:
                table_refs.append(j.table)

        for tref in table_refs:
            if tref.alias in sources_by_alias:
                raise InvariantError(
                    f"duplicate table alias {tref.alias!r} in FROM/JOIN clause",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            _check_not_internal_table(tref.schema_name, tref.table_name)
            if tref.schema_name is not None:
                raise InvariantError(
                    f"schema-qualified table {tref.schema_name}.{tref.table_name} is not supported; "
                    "reference registered ObjectType names directly",
                    code=SQL_UNKNOWN_OBJECT_TYPE,
                )

            cte_match = self._find_cte(ctes, tref.table_name)
            if cte_match is not None:
                sources_by_alias[tref.alias] = _BoundSource(
                    alias=tref.alias,
                    kind="cte",
                    canonical_name=cte_match.name,
                    model_cls=None,
                    pk_field=None,
                    fields=cte_match.columns,
                    field_lookup=_build_field_lookup(cte_match.columns),
                    masked_fields=cte_match.masked_columns,
                )
            else:
                canonical = _resolve_object_type_name(self.runtime.spec, tref.table_name)
                if allowed_types is not None and canonical not in allowed_types:
                    raise PermissionDeniedError(
                        f"object type {canonical!r} is outside the active scoped view"
                    )
                tdef = self.runtime.spec.get_object_type_def(canonical)
                cls = tdef.model_cls
                fields = tuple(cls.model_fields.keys())
                sources_by_alias[tref.alias] = _BoundSource(
                    alias=tref.alias,
                    kind="object_type",
                    canonical_name=canonical,
                    model_cls=cls,
                    pk_field=tdef.primary_key,
                    fields=fields,
                    field_lookup=_build_field_lookup(fields),
                    masked_fields=_active_masked_fields(cls, actor, masked_fields=tdef.masked_fields),
                )
                telemetry["referenced_object_types"].append(canonical)

        # Validate JOIN ON / WHERE / GROUP BY / HAVING / SELECT / ORDER BY
        for j in stmt.joins:
            if j.on_expr is not None:
                if _contains_aggregate(j.on_expr):
                    raise InvariantError(
                        "aggregate functions are not allowed in JOIN ON",
                        code=SQL_UNSUPPORTED_SYNTAX,
                    )
                self._validate_expr_structure(j.on_expr, sources_by_alias)
                _assert_no_masked_refs(j.on_expr, sources_by_alias, clause="JOIN ON")

        if stmt.where_expr is not None:
            if _contains_aggregate(stmt.where_expr):
                raise InvariantError(
                    "aggregate functions are not allowed in WHERE; use HAVING instead",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            self._validate_expr_structure(stmt.where_expr, sources_by_alias)
            _assert_no_masked_refs(stmt.where_expr, sources_by_alias, clause="WHERE")

        # Expand SELECT items (handling '*' and 'alias.*') and validate masking
        expanded_select: list[tuple[str, _Expr, bool, str | None]] = []
        # Each tuple: (output_col_name, expr, is_masked_projection, masked_label)
        select_alias_exprs: dict[str, tuple[_Expr, bool, str | None]] = {}
        used_names: dict[str, int] = {}

        def _unique_col_name(base: str) -> str:
            cnt = used_names.get(base, 0)
            used_names[base] = cnt + 1
            return base if cnt == 0 else f"{base}_{cnt + 1}"

        for idx, item in enumerate(stmt.select_items, start=1):
            if item.is_star:
                if not sources_by_alias:
                    raise InvariantError(
                        "SELECT * requires a FROM table",
                        code=SQL_UNSUPPORTED_SYNTAX,
                    )
                if item.star_qualifier is not None:
                    target_sources = [_resolve_alias(sources_by_alias, item.star_qualifier)]
                else:
                    target_sources = list(sources_by_alias.values())
                for src in target_sources:
                    for fname in src.fields:
                        col_expr = _ColumnRef(qualifier=src.alias, name=fname)
                        is_masked = fname in src.masked_fields
                        masked_label = (
                            f"{src.canonical_name}.{fname}" if is_masked else None
                        )
                        out_name = _unique_col_name(fname)
                        expanded_select.append((out_name, col_expr, is_masked, masked_label))
                        if is_masked and stmt.distinct:
                            raise InvariantError(
                                f"masked column {src.canonical_name}.{fname} cannot be used with SELECT DISTINCT",
                                code=SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
                            )
                        if is_masked and masked_label:
                            telemetry["masked_columns_applied"].append(masked_label)
                continue

            assert item.expr is not None
            _assert_no_nested_aggregate(item.expr)
            self._validate_expr_structure(item.expr, sources_by_alias)

            is_masked = False
            masked_label = None
            if isinstance(item.expr, _ColumnRef):
                src, fname = _resolve_column(item.expr, sources_by_alias)
                if fname in src.masked_fields:
                    if stmt.distinct:
                        raise InvariantError(
                            f"masked column {src.canonical_name}.{fname} cannot be used with SELECT DISTINCT",
                            code=SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
                        )
                    is_masked = True
                    masked_label = f"{src.canonical_name}.{fname}"
                    telemetry["masked_columns_applied"].append(masked_label)
            else:
                _assert_no_masked_refs(
                    item.expr, sources_by_alias, clause="SELECT expression / aggregate"
                )

            out_name = item.alias or _default_output_name(item.expr, idx)
            out_name = _unique_col_name(out_name)
            expanded_select.append((out_name, item.expr, is_masked, masked_label))
            if item.alias:
                select_alias_exprs[item.alias] = (item.expr, is_masked, masked_label)
                select_alias_exprs[item.alias.lower()] = (item.expr, is_masked, masked_label)

        # Resolve GROUP BY (supporting 1-based ordinals & SELECT aliases)
        resolved_group_by: list[_Expr] = []
        for gexpr in stmt.group_by:
            g_resolved = self._resolve_ordinal_or_alias(
                gexpr,
                expanded_select=expanded_select,
                select_alias_exprs=select_alias_exprs,
                sources_by_alias=sources_by_alias,
                clause="GROUP BY",
            )
            if _contains_aggregate(g_resolved):
                raise InvariantError(
                    "aggregate functions are not allowed in GROUP BY",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            self._validate_expr_structure(g_resolved, sources_by_alias)
            _assert_no_masked_refs(g_resolved, sources_by_alias, clause="GROUP BY")
            resolved_group_by.append(g_resolved)

        # Validate HAVING
        if stmt.having_expr is not None:
            _assert_no_nested_aggregate(stmt.having_expr)
            self._validate_expr_structure(stmt.having_expr, sources_by_alias)
            _assert_no_masked_refs(stmt.having_expr, sources_by_alias, clause="HAVING")

        # Validate & resolve ORDER BY (supporting 1-based ordinals & SELECT aliases)
        resolved_order_by: list[tuple[_Expr, str, str | None]] = []
        for oitem in stmt.order_by:
            o_resolved = self._resolve_ordinal_or_alias(
                oitem.expr,
                expanded_select=expanded_select,
                select_alias_exprs=select_alias_exprs,
                sources_by_alias=sources_by_alias,
                clause="ORDER BY",
            )
            _assert_no_nested_aggregate(o_resolved)
            self._validate_expr_structure(o_resolved, sources_by_alias)
            _assert_no_masked_refs(o_resolved, sources_by_alias, clause="ORDER BY")
            resolved_order_by.append((o_resolved, oitem.direction, oitem.nulls_order))

        # Validate BY-Object deduplication grains & record telemetry
        agg_exprs_all: list[_Expr] = [e for _, e, _, _ in expanded_select]
        if stmt.having_expr is not None:
            agg_exprs_all.append(stmt.having_expr)
        agg_exprs_all.extend(o for o, _, _ in resolved_order_by)
        dedup_targets_map: dict[_AggregateCall, _BoundSource] = {}
        for expr in agg_exprs_all:
            for node in _iter_expr_nodes(expr):
                if isinstance(node, _AggregateCall) and node.by_target is not None:
                    bound = _resolve_dedup_target(node.by_target, sources_by_alias)
                    dedup_targets_map[node] = bound
                    telemetry["deduplicated_aggregates"].append(
                        {
                            "function": node.func,
                            "by_target": node.by_target,
                            "resolved_alias": bound.alias,
                            "object_type": bound.canonical_name,
                        }
                    )

        # Determine aggregation mode & check ungrouped bare columns
        is_aggregated = bool(resolved_group_by) or (stmt.having_expr is not None) or any(
            _contains_aggregate(e) for _, e, _, _ in expanded_select
        )
        if is_aggregated:
            self._validate_grouping_rules(
                expanded_select=expanded_select,
                resolved_group_by=resolved_group_by,
                having_expr=stmt.having_expr,
                resolved_order_by=resolved_order_by,
                sources_by_alias=sources_by_alias,
            )

        # Safe predicate pushdown extraction
        pushdowns_by_alias = _extract_safe_pushdown_by_alias(
            stmt, sources_by_alias, spec=self.runtime.spec
        )
        for alias, filt in pushdowns_by_alias.items():
            src = sources_by_alias[alias]
            telemetry["pushdown_predicates"][src.canonical_name] = dict(filt)

        # Load rows per alias through Actor RLS + ColumnMaskingAspect
        loaded_rows_by_alias: dict[str, list[_Row]] = {}
        for alias, src in sources_by_alias.items():
            if src.kind == "cte":
                vtab = ctes[src.canonical_name]
                loaded_rows_by_alias[alias] = [
                    _Row(values={alias: dict(r)}, identities={alias: None})
                    for r in vtab.rows
                ]
            else:
                assert src.model_cls is not None and src.pk_field is not None
                push_filt = pushdowns_by_alias.get(alias)
                objs = self.runtime.query_objects(src.model_cls, actor, filters=push_filt)
                rows_for_alias: list[_Row] = []
                for obj in objs:
                    props = obj.model_dump(mode="python")
                    pk_val = str(props[src.pk_field])
                    rows_for_alias.append(
                        _Row(
                            values={alias: props},
                            identities={alias: (src.canonical_name, pk_val)},
                        )
                    )
                loaded_rows_by_alias[alias] = rows_for_alias

        # Execute FROM + JOIN pipeline
        if stmt.from_table is None:
            joined_rows: list[_Row] = [_Row(values={}, identities={})]
        else:
            joined_rows = list(loaded_rows_by_alias[stmt.from_table.alias])
            for j in stmt.joins:
                rhs_rows = loaded_rows_by_alias[j.table.alias]
                joined_rows = self._execute_join(
                    joined_rows,
                    rhs_rows,
                    join_clause=j,
                    sources_by_alias=sources_by_alias,
                )

        # Execute WHERE filter
        if stmt.where_expr is not None:
            filtered_rows = [
                r
                for r in joined_rows
                if _sql_truthy(self._eval_scalar(stmt.where_expr, r, sources_by_alias))
            ]
        else:
            filtered_rows = joined_rows

        # Execute GROUP BY / Aggregates / Projection + ORDER BY
        projected_pairs: list[tuple[dict[str, Any], list[Any]]] = []
        if is_aggregated:
            if resolved_group_by:
                buckets: dict[Any, list[_Row]] = {}
                for row in filtered_rows:
                    gkey = tuple(
                        _hashable_key(self._eval_scalar(ge, row, sources_by_alias))
                        for ge in resolved_group_by
                    )
                    buckets.setdefault(gkey, []).append(row)
                groups = list(buckets.values())
            else:
                groups = [filtered_rows]

            for grp in groups:
                if stmt.having_expr is not None:
                    hval = self._eval_group_expr(
                        stmt.having_expr, grp, sources_by_alias, dedup_targets_map
                    )
                    if not _sql_truthy(hval):
                        continue
                out_row: dict[str, Any] = {}
                for out_name, expr, _, _ in expanded_select:
                    out_row[out_name] = self._eval_group_expr(
                        expr, grp, sources_by_alias, dedup_targets_map
                    )
                ord_vals = [
                    self._eval_group_expr(oe, grp, sources_by_alias, dedup_targets_map)
                    for oe, _, _ in resolved_order_by
                ]
                projected_pairs.append((out_row, ord_vals))
        else:
            for row in filtered_rows:
                out_row = {}
                for out_name, expr, _, _ in expanded_select:
                    out_row[out_name] = self._eval_scalar(expr, row, sources_by_alias)
                ord_vals = [
                    self._eval_scalar(oe, row, sources_by_alias)
                    for oe, _, _ in resolved_order_by
                ]
                projected_pairs.append((out_row, ord_vals))

        # Apply ORDER BY (before DISTINCT if needed, or after — wait: apply ORDER BY then DISTINCT preserves order cleanly!)
        # Actually, standard SQL applies DISTINCT before ORDER BY (when ORDER BY references projected columns),
        # and applying DISTINCT before ORDER BY avoids duplicate ties.
        if stmt.distinct:
            seen_rows: set[Any] = set()
            deduped_pairs: list[tuple[dict[str, Any], list[Any]]] = []
            col_order = [name for name, _, _, _ in expanded_select]
            for out_row, ord_vals in projected_pairs:
                rkey = tuple(_hashable_key(out_row[c]) for c in col_order)
                if rkey in seen_rows:
                    continue
                seen_rows.add(rkey)
                deduped_pairs.append((out_row, ord_vals))
            projected_pairs = deduped_pairs

        if resolved_order_by:
            # Multi-key stable sort from least-significant key to most-significant key
            for key_idx in range(len(resolved_order_by) - 1, -1, -1):
                _, direction, nulls_order = resolved_order_by[key_idx]
                reverse = direction == "DESC"
                # Postgres defaults: ASC -> NULLS LAST, DESC -> NULLS FIRST
                eff_nulls = nulls_order or ("FIRST" if reverse else "LAST")
                non_nulls = [p for p in projected_pairs if p[1][key_idx] is not None]
                nulls = [p for p in projected_pairs if p[1][key_idx] is None]
                non_nulls.sort(
                    key=lambda p: _sort_value_key(p[1][key_idx]),
                    reverse=reverse,
                )
                projected_pairs = (nulls + non_nulls) if eff_nulls == "FIRST" else (non_nulls + nulls)

        all_rows = [p[0] for p in projected_pairs]

        # Apply OFFSET + LIMIT + safety cap
        sliced = all_rows[stmt.offset :] if stmt.offset else all_rows
        truncated = False
        eff_limit = row_cap
        if stmt.limit is not None:
            if stmt.limit <= row_cap:
                eff_limit = stmt.limit
            else:
                eff_limit = row_cap
        if len(sliced) > eff_limit:
            if stmt.limit is None or stmt.limit > row_cap:
                truncated = True
            sliced = sliced[:eff_limit]

        out_cols = tuple(name for name, _, _, _ in expanded_select)
        out_masked = frozenset(
            name for name, _, is_masked, _ in expanded_select if is_masked
        )
        plan = {
            "actor_id": actor.actor_id,
            "actor_role": actor.role,
            "sources": [
                {
                    "alias": s.alias,
                    "kind": s.kind,
                    "name": s.canonical_name,
                    "masked_fields_blocked": sorted(s.masked_fields),
                    "pushdown_eq": pushdowns_by_alias.get(s.alias, {}),
                }
                for s in sources_by_alias.values()
            ],
            "joins": [
                {"type": j.join_type, "alias": j.table.alias, "target": j.table.table_name}
                for j in stmt.joins
            ],
            "aggregated": is_aggregated,
            "distinct": stmt.distinct,
            "limit": stmt.limit,
            "offset": stmt.offset,
            "max_rows_cap": row_cap,
        }
        return (
            _VirtualTable(
                name="__result__",
                columns=out_cols,
                rows=sliced,
                masked_columns=out_masked,
            ),
            truncated,
            plan,
        )

    @staticmethod
    def _find_cte(ctes: Mapping[str, _VirtualTable], name: str) -> _VirtualTable | None:
        if name in ctes:
            return ctes[name]
        low = name.lower()
        for k, v in ctes.items():
            if k.lower() == low:
                return v
        return None

    def _validate_expr_structure(
        self,
        expr: _Expr,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> None:
        for node in _iter_expr_nodes(expr):
            if isinstance(node, _FuncCall) and node.name == "LINKED":
                _validate_linked_call(node, sources_by_alias)
            elif isinstance(node, _ColumnRef):
                # Skip validating bare aliases that are direct args of LINKED(...)
                pass
        # Validate all non-LINKED column refs properly
        self._validate_col_refs_recursive(expr, sources_by_alias)

    def _validate_col_refs_recursive(
        self,
        expr: _Expr,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> None:
        if isinstance(expr, _FuncCall) and expr.name == "LINKED":
            return
        if isinstance(expr, _ColumnRef):
            _resolve_column(expr, sources_by_alias)
            return
        if isinstance(expr, _UnaryOp):
            self._validate_col_refs_recursive(expr.operand, sources_by_alias)
        elif isinstance(expr, _BinaryOp):
            self._validate_col_refs_recursive(expr.left, sources_by_alias)
            self._validate_col_refs_recursive(expr.right, sources_by_alias)
        elif isinstance(expr, _IsNullExpr):
            self._validate_col_refs_recursive(expr.expr, sources_by_alias)
        elif isinstance(expr, _InExpr):
            self._validate_col_refs_recursive(expr.expr, sources_by_alias)
            for v in expr.values:
                self._validate_col_refs_recursive(v, sources_by_alias)
        elif isinstance(expr, _BetweenExpr):
            self._validate_col_refs_recursive(expr.expr, sources_by_alias)
            self._validate_col_refs_recursive(expr.low, sources_by_alias)
            self._validate_col_refs_recursive(expr.high, sources_by_alias)
        elif isinstance(expr, _LikeExpr):
            self._validate_col_refs_recursive(expr.expr, sources_by_alias)
            self._validate_col_refs_recursive(expr.pattern, sources_by_alias)
        elif isinstance(expr, _CaseExpr):
            if expr.base is not None:
                self._validate_col_refs_recursive(expr.base, sources_by_alias)
            for c, r in expr.branches:
                self._validate_col_refs_recursive(c, sources_by_alias)
                self._validate_col_refs_recursive(r, sources_by_alias)
            if expr.else_expr is not None:
                self._validate_col_refs_recursive(expr.else_expr, sources_by_alias)
        elif isinstance(expr, _CastExpr):
            self._validate_col_refs_recursive(expr.expr, sources_by_alias)
        elif isinstance(expr, _FuncCall):
            for a in expr.args:
                self._validate_col_refs_recursive(a, sources_by_alias)
        elif isinstance(expr, _AggregateCall):
            if expr.arg is not None:
                self._validate_col_refs_recursive(expr.arg, sources_by_alias)

    @staticmethod
    def _resolve_ordinal_or_alias(
        expr: _Expr,
        *,
        expanded_select: Sequence[tuple[str, _Expr, bool, str | None]],
        select_alias_exprs: Mapping[str, tuple[_Expr, bool, str | None]],
        sources_by_alias: Mapping[str, _BoundSource],
        clause: str,
    ) -> _Expr:
        if isinstance(expr, _Literal) and isinstance(expr.value, int) and not isinstance(expr.value, bool):
            idx = expr.value
            if idx < 1 or idx > len(expanded_select):
                raise InvariantError(
                    f"{clause} ordinal {idx} out of range (1..{len(expanded_select)})",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            _, target_expr, is_masked, masked_label = expanded_select[idx - 1]
            if is_masked:
                raise InvariantError(
                    f"masked column {masked_label} cannot be used via {clause} ordinal {idx}",
                    code=SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
                )
            return target_expr

        if isinstance(expr, _ColumnRef) and expr.qualifier is None:
            hit = select_alias_exprs.get(expr.name) or select_alias_exprs.get(expr.name.lower())
            if hit is not None:
                target_expr, is_masked, masked_label = hit
                if is_masked:
                    raise InvariantError(
                        f"masked column {masked_label} cannot be used via {clause} alias {expr.name!r}",
                        code=SQL_MASKED_FIELD_PREDICATE_FORBIDDEN,
                    )
                return target_expr
        return expr

    @staticmethod
    def _validate_grouping_rules(
        *,
        expanded_select: Sequence[tuple[str, _Expr, bool, str | None]],
        resolved_group_by: Sequence[_Expr],
        having_expr: _Expr | None,
        resolved_order_by: Sequence[tuple[_Expr, str, str | None]],
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> None:
        grouped_cols: set[tuple[str, str]] = set()
        grouped_pk_aliases: set[str] = set()
        grouped_exprs: set[_Expr] = set(resolved_group_by)
        for ge in resolved_group_by:
            if isinstance(ge, _ColumnRef):
                src, fname = _resolve_column(ge, sources_by_alias)
                grouped_cols.add((src.alias, fname))
                if src.pk_field == fname:
                    grouped_pk_aliases.add(src.alias)

        def _check_grouped(expr: _Expr) -> None:
            if isinstance(expr, _AggregateCall) or isinstance(expr, _Literal):
                return
            if expr in grouped_exprs:
                return
            if isinstance(expr, _ColumnRef):
                src, fname = _resolve_column(expr, sources_by_alias)
                if (src.alias, fname) in grouped_cols or src.alias in grouped_pk_aliases:
                    return
                raise InvariantError(
                    f"column {src.alias}.{fname} must appear in GROUP BY or be inside an aggregate function",
                    code=SQL_UNGROUPED_COLUMN,
                )
            if isinstance(expr, _UnaryOp):
                _check_grouped(expr.operand)
            elif isinstance(expr, _BinaryOp):
                _check_grouped(expr.left)
                _check_grouped(expr.right)
            elif isinstance(expr, _IsNullExpr):
                _check_grouped(expr.expr)
            elif isinstance(expr, _InExpr):
                _check_grouped(expr.expr)
                for v in expr.values:
                    _check_grouped(v)
            elif isinstance(expr, _BetweenExpr):
                _check_grouped(expr.expr)
                _check_grouped(expr.low)
                _check_grouped(expr.high)
            elif isinstance(expr, _LikeExpr):
                _check_grouped(expr.expr)
                _check_grouped(expr.pattern)
            elif isinstance(expr, _CaseExpr):
                if expr.base is not None:
                    _check_grouped(expr.base)
                for c, r in expr.branches:
                    _check_grouped(c)
                    _check_grouped(r)
                if expr.else_expr is not None:
                    _check_grouped(expr.else_expr)
            elif isinstance(expr, _CastExpr):
                _check_grouped(expr.expr)
            elif isinstance(expr, _FuncCall):
                if expr.name == "LINKED":
                    return
                for a in expr.args:
                    _check_grouped(a)

        for _, expr, _, _ in expanded_select:
            _check_grouped(expr)
        if having_expr is not None:
            _check_grouped(having_expr)
        for oexpr, _, _ in resolved_order_by:
            _check_grouped(oexpr)

    # -- Join execution (with hash-join fast path for equi-joins) ----------
    def _execute_join(
        self,
        left_rows: list[_Row],
        right_rows: list[_Row],
        *,
        join_clause: _JoinClause,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> list[_Row]:
        rhs_alias = join_clause.table.alias
        rhs_src = sources_by_alias[rhs_alias]
        rhs_null_vals = {f: None for f in rhs_src.fields}

        left_aliases = list(left_rows[0].values.keys()) if left_rows else []
        if not left_aliases:
            for a in sources_by_alias:
                if a == rhs_alias:
                    break
                left_aliases.append(a)
        left_null_vals = {
            a: {f: None for f in sources_by_alias[a].fields} for a in left_aliases
        }
        left_null_ids = {a: None for a in left_aliases}

        def _combine(lr: _Row, rr: _Row) -> _Row:
            vals = dict(lr.values)
            vals.update(rr.values)
            ids = dict(lr.identities)
            ids.update(rr.identities)
            return _Row(values=vals, identities=ids)

        def _pad_right(lr: _Row) -> _Row:
            vals = dict(lr.values)
            vals[rhs_alias] = dict(rhs_null_vals)
            ids = dict(lr.identities)
            ids[rhs_alias] = None
            return _Row(values=vals, identities=ids)

        def _pad_left(rr: _Row) -> _Row:
            vals = {a: dict(v) for a, v in left_null_vals.items()}
            vals.update(rr.values)
            ids = dict(left_null_ids)
            ids.update(rr.identities)
            return _Row(values=vals, identities=ids)

        jtype = join_clause.join_type
        on_expr = join_clause.on_expr

        if jtype == "CROSS":
            if len(left_rows) * len(right_rows) > self.max_intermediate_rows:
                raise InvariantError(
                    f"CROSS JOIN intermediate size exceeds max_intermediate_rows ({self.max_intermediate_rows})",
                    code=SQL_ROW_LIMIT_EXCEEDED,
                )
            return [_combine(lr, rr) for lr in left_rows for rr in right_rows]

        assert on_expr is not None

        # Detect equi-join key pair (left_side_col = rhs_col) for O(N+M) hash join
        equi_pair = self._find_equi_join_pair(on_expr, left_aliases, rhs_alias, sources_by_alias)
        result: list[_Row] = []
        matched_right_indices: set[int] = set()

        if equi_pair is not None:
            left_expr, rhs_field = equi_pair
            rhs_index: dict[Any, list[tuple[int, _Row]]] = {}
            for r_idx, rr in enumerate(right_rows):
                rk = rr.values[rhs_alias].get(rhs_field)
                if rk is None:
                    continue
                rhs_index.setdefault(_hashable_key(rk), []).append((r_idx, rr))

            for lr in left_rows:
                lv = self._eval_scalar(left_expr, lr, sources_by_alias)
                candidates = rhs_index.get(_hashable_key(lv), []) if lv is not None else []
                matched_any = False
                for r_idx, rr in candidates:
                    cand = _combine(lr, rr)
                    if _sql_truthy(self._eval_scalar(on_expr, cand, sources_by_alias)):
                        result.append(cand)
                        matched_any = True
                        matched_right_indices.add(r_idx)
                        if len(result) > self.max_intermediate_rows:
                            raise InvariantError(
                                f"JOIN intermediate row count exceeded {self.max_intermediate_rows}",
                                code=SQL_ROW_LIMIT_EXCEEDED,
                            )
                if not matched_any and jtype == "LEFT":
                    result.append(_pad_right(lr))
        else:
            for lr in left_rows:
                matched_any = False
                for r_idx, rr in enumerate(right_rows):
                    cand = _combine(lr, rr)
                    if _sql_truthy(self._eval_scalar(on_expr, cand, sources_by_alias)):
                        result.append(cand)
                        matched_any = True
                        matched_right_indices.add(r_idx)
                        if len(result) > self.max_intermediate_rows:
                            raise InvariantError(
                                f"JOIN intermediate row count exceeded {self.max_intermediate_rows}",
                                code=SQL_ROW_LIMIT_EXCEEDED,
                            )
                if not matched_any and jtype == "LEFT":
                    result.append(_pad_right(lr))

        if jtype == "RIGHT":
            for r_idx, rr in enumerate(right_rows):
                if r_idx not in matched_right_indices:
                    result.append(_pad_left(rr))

        return result

    @staticmethod
    def _find_equi_join_pair(
        on_expr: _Expr,
        left_aliases: Sequence[str],
        rhs_alias: str,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> tuple[_ColumnRef, str] | None:
        left_set = set(left_aliases)
        for conj in _extract_top_level_and_conjuncts(on_expr):
            if not isinstance(conj, _BinaryOp) or conj.op != "=":
                continue
            if isinstance(conj.left, _ColumnRef) and isinstance(conj.right, _ColumnRef):
                ls, lf = _resolve_column(conj.left, sources_by_alias)
                rs, rf = _resolve_column(conj.right, sources_by_alias)
                if ls.alias in left_set and rs.alias == rhs_alias:
                    return (_ColumnRef(ls.alias, lf), rf)
                if rs.alias in left_set and ls.alias == rhs_alias:
                    return (_ColumnRef(rs.alias, rf), lf)
        return None

    # -- Expression evaluation ---------------------------------------------
    def _eval_scalar(
        self,
        expr: _Expr,
        row: _Row,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> Any:
        if isinstance(expr, _Literal):
            return expr.value

        if isinstance(expr, _ColumnRef):
            src, fname = _resolve_column(expr, sources_by_alias)
            return row.values[src.alias].get(fname)

        if isinstance(expr, _UnaryOp):
            val = self._eval_scalar(expr.operand, row, sources_by_alias)
            if expr.op == "NOT":
                return None if val is None else (not bool(val))
            if val is None:
                return None
            if not _is_number(val):
                raise InvariantError(
                    f"unary {expr.op} requires numeric operand, got {type(val).__name__}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            return +val if expr.op == "+" else -val

        if isinstance(expr, _BinaryOp):
            op = expr.op
            if op == "AND":
                lv = self._eval_scalar(expr.left, row, sources_by_alias)
                if lv is False:
                    return False
                rv = self._eval_scalar(expr.right, row, sources_by_alias)
                if rv is False:
                    return False
                if lv is True and rv is True:
                    return True
                return None
            if op == "OR":
                lv = self._eval_scalar(expr.left, row, sources_by_alias)
                if lv is True:
                    return True
                rv = self._eval_scalar(expr.right, row, sources_by_alias)
                if rv is True:
                    return True
                if lv is False and rv is False:
                    return False
                return None

            lv = self._eval_scalar(expr.left, row, sources_by_alias)
            rv = self._eval_scalar(expr.right, row, sources_by_alias)

            if op in ("=", "!=", "<>", "<", "<=", ">", ">="):
                return _sql_compare(op, lv, rv)

            if op == "||":
                if lv is None or rv is None:
                    return None
                return f"{lv}{rv}"

            # Arithmetic
            if lv is None or rv is None:
                return None
            if not (_is_number(lv) and _is_number(rv)):
                raise InvariantError(
                    f"arithmetic operator {op!r} requires numbers, got {type(lv).__name__} and {type(rv).__name__}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            if op == "+":
                return lv + rv
            if op == "-":
                return lv - rv
            if op == "*":
                return lv * rv
            if op == "/":
                if rv == 0:
                    return None
                return lv / rv
            if op == "%":
                if rv == 0:
                    return None
                return lv % rv
            raise InvariantError(f"unsupported binary op {op!r}", code=SQL_UNSUPPORTED_SYNTAX)

        if isinstance(expr, _IsNullExpr):
            val = self._eval_scalar(expr.expr, row, sources_by_alias)
            is_null = val is None
            return (not is_null) if expr.negated else is_null

        if isinstance(expr, _InExpr):
            lv = self._eval_scalar(expr.expr, row, sources_by_alias)
            if lv is None:
                return None
            has_null = False
            matched = False
            for item_expr in expr.values:
                rv = self._eval_scalar(item_expr, row, sources_by_alias)
                if rv is None:
                    has_null = True
                elif _sql_compare("=", lv, rv) is True:
                    matched = True
                    break
            if expr.negated:
                if matched:
                    return False
                return None if has_null else True
            if matched:
                return True
            return None if has_null else False

        if isinstance(expr, _BetweenExpr):
            v = self._eval_scalar(expr.expr, row, sources_by_alias)
            lo = self._eval_scalar(expr.low, row, sources_by_alias)
            hi = self._eval_scalar(expr.high, row, sources_by_alias)
            ge_lo = _sql_compare(">=", v, lo)
            le_hi = _sql_compare("<=", v, hi)
            if ge_lo is False or le_hi is False:
                in_range: bool | None = False
            elif ge_lo is True and le_hi is True:
                in_range = True
            else:
                in_range = None
            if in_range is None:
                return None
            return (not in_range) if expr.negated else in_range

        if isinstance(expr, _LikeExpr):
            v = self._eval_scalar(expr.expr, row, sources_by_alias)
            pat = self._eval_scalar(expr.pattern, row, sources_by_alias)
            if v is None or pat is None:
                return None
            ok = _sql_like_match(str(v), str(pat), case_insensitive=expr.case_insensitive)
            return (not ok) if expr.negated else ok

        if isinstance(expr, _CaseExpr):
            if expr.base is not None:
                bval = self._eval_scalar(expr.base, row, sources_by_alias)
                for cond, res in expr.branches:
                    cval = self._eval_scalar(cond, row, sources_by_alias)
                    if _sql_compare("=", bval, cval) is True:
                        return self._eval_scalar(res, row, sources_by_alias)
            else:
                for cond, res in expr.branches:
                    if _sql_truthy(self._eval_scalar(cond, row, sources_by_alias)):
                        return self._eval_scalar(res, row, sources_by_alias)
            if expr.else_expr is not None:
                return self._eval_scalar(expr.else_expr, row, sources_by_alias)
            return None

        if isinstance(expr, _CastExpr):
            val = self._eval_scalar(expr.expr, row, sources_by_alias)
            if val is None:
                return None
            t = expr.target_type
            try:
                if t in ("INT", "INTEGER", "BIGINT"):
                    return int(float(val)) if isinstance(val, str) else int(val)
                if t in ("FLOAT", "REAL", "DOUBLE", "NUMERIC", "DECIMAL"):
                    return float(val)
                if t in ("TEXT", "VARCHAR", "CHAR", "STRING"):
                    return str(val)
                if t in ("BOOL", "BOOLEAN"):
                    if isinstance(val, str):
                        return val.strip().lower() in ("true", "1", "t", "yes")
                    return bool(val)
            except (ValueError, TypeError) as exc:
                raise InvariantError(
                    f"CAST({val!r} AS {t}) failed: {exc}",
                    code=SQL_UNSUPPORTED_SYNTAX,
                ) from exc
            return val

        if isinstance(expr, _FuncCall):
            return self._eval_scalar_func(expr, row, sources_by_alias)

        raise InvariantError(
            f"unexpected expression node {type(expr).__name__}",
            code=SQL_UNSUPPORTED_SYNTAX,
        )

    def _eval_scalar_func(
        self,
        call: _FuncCall,
        row: _Row,
        sources_by_alias: Mapping[str, _BoundSource],
    ) -> Any:
        name = call.name
        if name == "LINKED":
            a0, a1, a2 = call.args
            assert isinstance(a0, _ColumnRef) and isinstance(a1, _Literal) and isinstance(a2, _ColumnRef)
            src_a = _resolve_alias(sources_by_alias, a0.name)
            src_b = _resolve_alias(sources_by_alias, a2.name)
            id_a = row.identities.get(src_a.alias)
            id_b = row.identities.get(src_b.alias)
            if id_a is None or id_b is None:
                return False
            link_type = str(a1.value)
            return bool(
                self.runtime.link_exists(link_type, id_a[0], id_a[1], id_b[0], id_b[1])
            )

        vals = [self._eval_scalar(a, row, sources_by_alias) for a in call.args]
        if name == "COALESCE":
            for v in vals:
                if v is not None:
                    return v
            return None
        if name == "NULLIF":
            if len(vals) != 2:
                raise InvariantError("NULLIF requires 2 arguments", code=SQL_UNSUPPORTED_SYNTAX)
            return None if _sql_compare("=", vals[0], vals[1]) is True else vals[0]
        if name == "LOWER":
            if len(vals) != 1:
                raise InvariantError("LOWER requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else str(vals[0]).lower()
        if name == "UPPER":
            if len(vals) != 1:
                raise InvariantError("UPPER requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else str(vals[0]).upper()
        if name == "TRIM":
            if len(vals) not in (1, 2):
                raise InvariantError("TRIM requires 1 or 2 arguments", code=SQL_UNSUPPORTED_SYNTAX)
            if vals[0] is None:
                return None
            return str(vals[0]).strip(None if len(vals) == 1 or vals[1] is None else str(vals[1]))
        if name == "LENGTH":
            if len(vals) != 1:
                raise InvariantError("LENGTH requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else len(str(vals[0]))
        if name in ("SUBSTR", "SUBSTRING"):
            if len(vals) not in (2, 3):
                raise InvariantError(f"{name} requires 2 or 3 arguments", code=SQL_UNSUPPORTED_SYNTAX)
            if vals[0] is None or vals[1] is None:
                return None
            s = str(vals[0])
            start = max(0, int(vals[1]) - 1)  # SQL 1-based indexing
            if len(vals) == 3:
                if vals[2] is None:
                    return None
                return s[start : start + max(0, int(vals[2]))]
            return s[start:]
        if name == "CONCAT":
            return "".join("" if v is None else str(v) for v in vals)
        if name == "ABS":
            if len(vals) != 1:
                raise InvariantError("ABS requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else abs(vals[0])
        if name == "ROUND":
            if len(vals) not in (1, 2):
                raise InvariantError("ROUND requires 1 or 2 arguments", code=SQL_UNSUPPORTED_SYNTAX)
            if vals[0] is None:
                return None
            digits = 0 if len(vals) == 1 or vals[1] is None else int(vals[1])
            return round(float(vals[0]), digits)
        if name == "FLOOR":
            if len(vals) != 1:
                raise InvariantError("FLOOR requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else math.floor(float(vals[0]))
        if name in ("CEIL", "CEILING"):
            if len(vals) != 1:
                raise InvariantError(f"{name} requires 1 argument", code=SQL_UNSUPPORTED_SYNTAX)
            return None if vals[0] is None else math.ceil(float(vals[0]))
        raise InvariantError(f"unsupported scalar function {name!r}", code=SQL_UNSUPPORTED_SYNTAX)

    # -- Group / Aggregate evaluation (including SUM(x BY Object)) ---------
    def _eval_group_expr(
        self,
        expr: _Expr,
        group_rows: Sequence[_Row],
        sources_by_alias: Mapping[str, _BoundSource],
        dedup_targets_map: Mapping[_AggregateCall, _BoundSource],
    ) -> Any:
        if isinstance(expr, _AggregateCall):
            return self._eval_aggregate(expr, group_rows, sources_by_alias, dedup_targets_map)
        if isinstance(expr, _Literal):
            return expr.value
        if isinstance(expr, _ColumnRef):
            if not group_rows:
                return None
            return self._eval_scalar(expr, group_rows[0], sources_by_alias)
        if isinstance(expr, _UnaryOp):
            val = self._eval_group_expr(expr.operand, group_rows, sources_by_alias, dedup_targets_map)
            if expr.op == "NOT":
                return None if val is None else (not bool(val))
            if val is None:
                return None
            return +val if expr.op == "+" else -val
        if isinstance(expr, _BinaryOp):
            op = expr.op
            if op == "AND":
                lv = self._eval_group_expr(expr.left, group_rows, sources_by_alias, dedup_targets_map)
                if lv is False:
                    return False
                rv = self._eval_group_expr(expr.right, group_rows, sources_by_alias, dedup_targets_map)
                if rv is False:
                    return False
                return True if (lv is True and rv is True) else None
            if op == "OR":
                lv = self._eval_group_expr(expr.left, group_rows, sources_by_alias, dedup_targets_map)
                if lv is True:
                    return True
                rv = self._eval_group_expr(expr.right, group_rows, sources_by_alias, dedup_targets_map)
                if rv is True:
                    return True
                return False if (lv is False and rv is False) else None
            lv = self._eval_group_expr(expr.left, group_rows, sources_by_alias, dedup_targets_map)
            rv = self._eval_group_expr(expr.right, group_rows, sources_by_alias, dedup_targets_map)
            if op in ("=", "!=", "<>", "<", "<=", ">", ">="):
                return _sql_compare(op, lv, rv)
            if op == "||":
                return None if (lv is None or rv is None) else f"{lv}{rv}"
            if lv is None or rv is None:
                return None
            if op == "+":
                return lv + rv
            if op == "-":
                return lv - rv
            if op == "*":
                return lv * rv
            if op == "/":
                return None if rv == 0 else lv / rv
            if op == "%":
                return None if rv == 0 else lv % rv
        if isinstance(expr, _IsNullExpr):
            v = self._eval_group_expr(expr.expr, group_rows, sources_by_alias, dedup_targets_map)
            return (v is not None) if expr.negated else (v is None)
        if isinstance(expr, _InExpr):
            lv = self._eval_group_expr(expr.expr, group_rows, sources_by_alias, dedup_targets_map)
            if lv is None:
                return None
            vals = [
                self._eval_group_expr(ve, group_rows, sources_by_alias, dedup_targets_map)
                for ve in expr.values
            ]
            has_null = any(v is None for v in vals)
            matched = any(v is not None and _sql_compare("=", lv, v) is True for v in vals)
            if expr.negated:
                return False if matched else (None if has_null else True)
            return True if matched else (None if has_null else False)
        if isinstance(expr, _BetweenExpr):
            v = self._eval_group_expr(expr.expr, group_rows, sources_by_alias, dedup_targets_map)
            lo = self._eval_group_expr(expr.low, group_rows, sources_by_alias, dedup_targets_map)
            hi = self._eval_group_expr(expr.high, group_rows, sources_by_alias, dedup_targets_map)
            ge_lo = _sql_compare(">=", v, lo)
            le_hi = _sql_compare("<=", v, hi)
            if ge_lo is False or le_hi is False:
                in_range: bool | None = False
            elif ge_lo is True and le_hi is True:
                in_range = True
            else:
                in_range = None
            return None if in_range is None else ((not in_range) if expr.negated else in_range)
        if isinstance(expr, _LikeExpr):
            v = self._eval_group_expr(expr.expr, group_rows, sources_by_alias, dedup_targets_map)
            p = self._eval_group_expr(expr.pattern, group_rows, sources_by_alias, dedup_targets_map)
            if v is None or p is None:
                return None
            ok = _sql_like_match(str(v), str(p), case_insensitive=expr.case_insensitive)
            return (not ok) if expr.negated else ok
        if isinstance(expr, _CaseExpr):
            if expr.base is not None:
                bval = self._eval_group_expr(expr.base, group_rows, sources_by_alias, dedup_targets_map)
                for cond, res in expr.branches:
                    cval = self._eval_group_expr(cond, group_rows, sources_by_alias, dedup_targets_map)
                    if _sql_compare("=", bval, cval) is True:
                        return self._eval_group_expr(res, group_rows, sources_by_alias, dedup_targets_map)
            else:
                for cond, res in expr.branches:
                    if _sql_truthy(self._eval_group_expr(cond, group_rows, sources_by_alias, dedup_targets_map)):
                        return self._eval_group_expr(res, group_rows, sources_by_alias, dedup_targets_map)
            if expr.else_expr is not None:
                return self._eval_group_expr(expr.else_expr, group_rows, sources_by_alias, dedup_targets_map)
            return None
        if isinstance(expr, _CastExpr):
            val = self._eval_group_expr(expr.expr, group_rows, sources_by_alias, dedup_targets_map)
            return self._eval_scalar(_CastExpr(_Literal(val), expr.target_type), _Row({}, {}), sources_by_alias)
        if isinstance(expr, _FuncCall):
            if expr.name == "LINKED":
                raise InvariantError(
                    "LINKED(...) cannot be evaluated as a post-group expression; place it in JOIN ON or WHERE",
                    code=SQL_UNSUPPORTED_SYNTAX,
                )
            eval_args = tuple(
                _Literal(self._eval_group_expr(a, group_rows, sources_by_alias, dedup_targets_map))
                for a in expr.args
            )
            return self._eval_scalar_func(_FuncCall(expr.name, eval_args), _Row({}, {}), sources_by_alias)
        raise InvariantError(
            f"unsupported grouped expression {type(expr).__name__}",
            code=SQL_UNSUPPORTED_SYNTAX,
        )

    def _eval_aggregate(
        self,
        agg: _AggregateCall,
        group_rows: Sequence[_Row],
        sources_by_alias: Mapping[str, _BoundSource],
        dedup_targets_map: Mapping[_AggregateCall, _BoundSource],
    ) -> Any:
        fn = agg.func

        # Object-identity deduplicated aggregate: AGG(expr BY Object) / COUNT(BY Object)
        if agg.by_target is not None:
            bound = dedup_targets_map[agg]
            if agg.arg is None:
                # COUNT(BY target) or COUNT(* BY target)
                identities = {
                    row.identities[bound.alias]
                    for row in group_rows
                    if row.identities.get(bound.alias) is not None
                }
                return len(identities)

            per_identity: dict[tuple[str, str], Any] = {}
            for row in group_rows:
                ident = row.identities.get(bound.alias)
                if ident is None:
                    continue
                val = self._eval_scalar(agg.arg, row, sources_by_alias)
                if ident in per_identity:
                    if per_identity[ident] != val:
                        raise InvariantError(
                            f"{fn}(... BY {agg.by_target}) evaluated to conflicting values "
                            f"({per_identity[ident]!r} vs {val!r}) for the same {ident[0]}:{ident[1]}; "
                            "expression must be functionally determined by the BY object",
                            code=SQL_DEDUP_GRAIN_CONFLICT,
                        )
                    continue
                per_identity[ident] = val
            values = [v for v in per_identity.values() if v is not None]
        else:
            if fn == "COUNT" and agg.arg is None:
                return len(group_rows)
            assert agg.arg is not None
            values = [
                v
                for row in group_rows
                if (v := self._eval_scalar(agg.arg, row, sources_by_alias)) is not None
            ]

        if agg.distinct:
            seen: set[Any] = set()
            uniq: list[Any] = []
            for v in values:
                hk = _hashable_key(v)
                if hk in seen:
                    continue
                seen.add(hk)
                uniq.append(v)
            values = uniq

        if fn == "COUNT":
            return len(values)

        if not values:
            return None

        if fn in ("SUM", "AVG"):
            for v in values:
                if not _is_number(v):
                    raise InvariantError(
                        f"{fn}(...) requires numeric values, got {type(v).__name__}",
                        code=SQL_UNSUPPORTED_SYNTAX,
                    )
            total = sum(values)
            if fn == "SUM":
                return total
            return total / len(values)

        if fn == "MIN":
            return min(values, key=_sort_value_key)
        if fn == "MAX":
            return max(values, key=_sort_value_key)
        raise InvariantError(f"unsupported aggregate {fn!r}", code=SQL_UNSUPPORTED_SYNTAX)


# ---------------------------------------------------------------------------
# Functional convenience entry points
# ---------------------------------------------------------------------------
def execute_semantic_sql(
    runtime: OntologyRuntime,
    sql: str,
    actor: Actor,
    *,
    view: str | ScopedViewSpec | None = None,
    view_tags: Sequence[str] | None = None,
    enforce_view_scope: bool = True,
    max_rows: int = 1000,
) -> SqlQueryResult:
    """Execute one read-only semantic ANSI SQL query against ``runtime``."""
    shell = OntologySqlShell(runtime, max_rows=max_rows)
    return shell.query(
        sql,
        actor,
        view=view,
        view_tags=view_tags,
        enforce_view_scope=enforce_view_scope,
        max_rows=max_rows,
    )


def describe_sql_schema(
    spec: OntologySpec,
    *,
    actor: Actor | None = None,
    view: str | ScopedViewSpec | None = None,
    view_tags: Sequence[str] | None = None,
    enforce_view_scope: bool = True,
) -> dict[str, Any]:
    """Describe visible ontology ObjectTypes as logical read-only SQL tables."""
    if (view is not None or view_tags is not None) and enforce_view_scope:
        visible = resolve_scoped_names(
            spec,
            actor=actor,
            view=view,
            view_tags=view_tags,
            public_only=True,
        )["object_types"]
    else:
        visible = set(spec.object_types)

    tables: list[dict[str, Any]] = []
    referenced_vts: set[str] = set()
    vt_queue: list[str] = []
    for name, cls in spec.object_types.items():
        if name not in visible:
            continue
        tdef = spec.get_object_type_def(name)
        active_masked = (
            _active_masked_fields(cls, actor, masked_fields=tdef.masked_fields)
            if actor is not None
            else frozenset(tdef.masked_fields.keys())
        )
        obj_props = tdef.object_properties
        cols: list[dict[str, Any]] = []
        for fname, finfo in cls.model_fields.items():
            col_entry: dict[str, Any] = {
                "name": fname,
                "primary_key": fname == tdef.primary_key,
                "masked_for_actor": fname in active_masked,
            }
            if fname in obj_props:
                col_entry["references"] = obj_props[fname].range
                col_entry["cardinality"] = obj_props[fname].cardinality
            else:
                vt_meta = extract_value_object_meta(finfo)
                if vt_meta is not None:
                    vt_name = vt_meta[0].__name__
                    col_entry["value_type"] = vt_name
                    col_entry["multiple"] = vt_meta[1]
                    if vt_name not in referenced_vts:
                        referenced_vts.add(vt_name)
                        vt_queue.append(vt_name)
            cols.append(col_entry)
        tables.append(
            {
                "table": name,
                "primary_key": tdef.primary_key,
                "indexed_fields": list(tdef.indexed_fields),
                "columns": cols,
            }
        )

    while vt_queue:
        cur_vt = vt_queue.pop(0)
        vtdef = spec.value_type_defs.get(cur_vt)
        if vtdef is None:
            continue
        for sub_vt in vtdef.nested_value_types:
            if sub_vt not in referenced_vts:
                referenced_vts.add(sub_vt)
                vt_queue.append(sub_vt)

    value_types_out: list[dict[str, Any]] = []
    for vt_name, vtdef in spec.value_type_defs.items():
        if vt_name not in referenced_vts:
            continue
        vcols: list[dict[str, Any]] = []
        for fname, finfo in vtdef.model_cls.model_fields.items():
            ventry: dict[str, Any] = {"name": fname}
            vt_meta = extract_value_object_meta(finfo)
            if vt_meta is not None:
                ventry["value_type"] = vt_meta[0].__name__
                ventry["multiple"] = vt_meta[1]
            vcols.append(ventry)
        value_types_out.append(
            {
                "name": vt_name,
                "nested_value_types": list(vtdef.nested_value_types),
                "fields": vcols,
            }
        )

    links = [
        {
            "link_type": decl.name,
            "source_table": decl.domain,
            "target_table": decl.range,
            "field": decl.field,
            "cardinality": decl.cardinality,
        }
        for decl in spec.object_properties.values()
        if decl.domain in visible and decl.range in visible
    ]
    return {
        "dialect": "open-ontology-ansi-sql-readonly",
        "supports_by_object_dedup": True,
        "by_object_syntax": "SUM(alias.field BY alias) / AVG(alias.field BY alias) / COUNT(BY alias)",
        "linked_predicate_syntax": "LINKED(source_alias, 'link_type', target_alias)",
        "tables": tables,
        "value_types": value_types_out,
        "links": links,
    }
