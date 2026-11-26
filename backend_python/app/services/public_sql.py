"""Política cerrada para SQL propuesto por Groq en consultas anónimas."""

from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.visitors import Visitor

from app.services.drawing_query import LAYERS


TABLES = frozenset(table.split(".")[1] for table, _ in LAYERS.values())
AGGREGATES_AND_SCALARS = frozenset("""
    count sum avg min max round abs ceil floor lower upper trim btrim length
    date_trunc date_part extract concat
""".split())
SPATIAL_FUNCTIONS = frozenset("""
    st_asgeojson st_astext st_transform st_setsrid st_srid st_makepoint st_centroid
    st_pointonsurface st_envelope st_buffer st_dwithin st_distance st_intersects
    st_contains st_within st_covers st_touches st_crosses st_overlaps st_area
    st_length st_x st_y st_geometrytype st_isempty st_isvalid st_union st_collect
    st_intersection st_extent st_makeenvelope st_geomfromtext
""".split())
SCALAR_TYPES = frozenset("""
    bool int2 int4 int8 float4 float8 numeric text varchar bpchar
    date timestamp timestamptz interval json jsonb
""".split())
OPERATORS = frozenset({
    "=", "<>", "!=", "<", ">", "<=", ">=", "+", "-", "*", "/", "%", "||",
    "~~", "~~*", "!~~", "!~~*", "BETWEEN", "NOT BETWEEN", "<->", "&&",
})
NODES = frozenset("""
    SelectStmt RangeVar RangeSubselect JoinExpr Alias ResTarget ColumnRef SortBy
    A_Const A_Star String Integer Float Boolean A_Expr FuncCall TypeCast TypeName
    BoolExpr NullTest BooleanTest SubLink CoalesceExpr CaseExpr CaseWhen MinMaxExpr
""".split())


class PublicSQLRejected(ValueError):
    pass


def _names(nodes):
    if not nodes or not all(isinstance(item, ast.String) for item in nodes):
        raise PublicSQLRejected
    return tuple(item.sval for item in nodes)


class _PublicSelect(Visitor):
    def visit(self, ancestors, node):
        if type(node).__name__ not in NODES:
            raise PublicSQLRejected

        if isinstance(node, ast.SelectStmt):
            if node.withClause or node.intoClause or node.lockingClause or node.valuesLists:
                raise PublicSQLRejected
        elif isinstance(node, ast.RangeVar):
            if node.catalogname or node.schemaname not in (None, "public") or node.relname not in TABLES:
                raise PublicSQLRejected
        elif isinstance(node, ast.FuncCall):
            names = _names(node.funcname)
            scalar = names[-1] in AGGREGATES_AND_SCALARS and names[:-1] in ((), ("pg_catalog",))
            spatial = names[-1] in SPATIAL_FUNCTIONS and names[:-1] in ((), ("public",))
            if not (scalar or spatial):
                raise PublicSQLRejected
        elif isinstance(node, ast.TypeName):
            names = _names(node.names)
            scalar = names[-1] in SCALAR_TYPES and (len(names) == 1 or len(names) == 2 and names[0] == "pg_catalog")
            geometry = names[-1] in {"geometry", "geography"} and (len(names) == 1 or len(names) == 2 and names[0] == "public")
            if node.setof or node.pct_type or node.arrayBounds or not (scalar or geometry):
                raise PublicSQLRejected
        elif isinstance(node, ast.SortBy):
            if node.useOp:
                raise PublicSQLRejected
        elif isinstance(node, ast.A_Expr):
            if node.name is not None:
                names = _names(node.name)
                if len(names) != 1 or names[0] not in OPERATORS:
                    raise PublicSQLRejected


def validate_public_select(sql: str) -> bool:
    try:
        statements = parse_sql(sql)
        if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
            return False
        _PublicSelect()(statements[0].stmt)
        return True
    except (ValueError, ParseError, RecursionError):
        return False
