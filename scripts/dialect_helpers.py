"""
Dialect-specific SQL helpers for multi-DB support.
Keeps PG/MSSQL/Oracle differences in one place.
"""

DIALECT_DRIVER_MAP = {
    'postgresql': 'postgresql+psycopg2',
    'mssql':      'mssql+pymssql',
    'oracle':     'oracle+oracledb',
}


def build_url(conn_config: dict) -> str:
    """Build SQLAlchemy connection URL from config dict."""
    import os
    dialect = conn_config['dialect']
    driver_prefix = DIALECT_DRIVER_MAP.get(dialect, dialect)
    user = os.environ.get('DB_USER', conn_config.get('username', ''))
    password = os.environ.get('DB_PASSWORD', conn_config.get('password', ''))
    host = conn_config['host']
    port = conn_config['port']
    database = conn_config['database']

    if dialect == 'oracle':
        service = conn_config.get('service_name', database)
        return f"{driver_prefix}://{user}:{password}@{host}:{port}/?service_name={service}"
    return f"{driver_prefix}://{user}:{password}@{host}:{port}/{database}"


class DialectHelper:
    """Flat helper — no inheritance, just if/elif branches."""

    def __init__(self, dialect: str):
        self.dialect = dialect.split('+')[0]  # handle 'mssql+pymssql' etc.

    # -- casting --
    def cast_text(self, col_expr: str) -> str:
        if self.dialect == 'mssql':
            return f"CAST({col_expr} AS NVARCHAR(MAX))"
        if self.dialect == 'oracle':
            return f"TO_CHAR({col_expr})"
        return f"{col_expr}::text"

    def cast_numeric(self, col_expr: str) -> str:
        if self.dialect == 'mssql':
            return f"CAST({col_expr} AS FLOAT)"
        if self.dialect == 'oracle':
            return f"TO_NUMBER({col_expr})"
        return f"{col_expr}::numeric"

    # -- functions --
    def random_order(self) -> str:
        if self.dialect == 'mssql':
            return "NEWID()"
        if self.dialect == 'oracle':
            return "DBMS_RANDOM.VALUE"
        return "RANDOM()"

    def string_length(self, col_expr: str) -> str:
        if self.dialect == 'mssql':
            return f"LEN({col_expr})"
        return f"LENGTH({col_expr})"

    def quote(self, name: str) -> str:
        """Quote identifier. All three support double-quotes."""
        return f'"{name}"'

    # -- full queries --
    def version_query(self) -> str:
        if self.dialect == 'mssql':
            return "SELECT @@VERSION"
        if self.dialect == 'oracle':
            return "SELECT banner FROM v$version WHERE ROWNUM = 1"
        return "SELECT version()"

    def row_estimate_query(self, table_name: str, schema: str = None) -> str:
        if self.dialect == 'mssql':
            return (
                f"SELECT SUM(p.rows) FROM sys.dm_db_partition_stats p "
                f"JOIN sys.tables t ON p.object_id = t.object_id "
                f"WHERE t.name = '{table_name}' AND p.index_id < 2"
            )
        if self.dialect == 'oracle':
            return (
                f"SELECT NVL(num_rows, 0) FROM all_tables "
                f"WHERE table_name = UPPER('{table_name}')"
            )
        return f"SELECT reltuples::bigint FROM pg_class WHERE relname = '{table_name}'"

    def table_size_query(self, full_name: str, table_name: str = None) -> str | None:
        if self.dialect == 'mssql':
            return (
                f"SELECT SUM(a.total_pages) * 8.0 / 1024 FROM sys.tables t "
                f"JOIN sys.indexes i ON t.object_id = i.object_id "
                f"JOIN sys.partitions p ON i.object_id = p.object_id AND i.index_id = p.index_id "
                f"JOIN sys.allocation_units a ON p.partition_id = a.container_id "
                f"WHERE t.name = '{table_name or full_name}'"
            )
        if self.dialect == 'oracle':
            tname = table_name or full_name.split('.')[-1]
            return (
                f"SELECT NVL(bytes/1024/1024, 0) FROM user_segments "
                f"WHERE segment_name = UPPER('{tname}')"
            )
        return f"SELECT pg_total_relation_size('{full_name}') / (1024*1024.0)"

    def count_query(self, full_name: str) -> str:
        return f"SELECT COUNT(*) FROM {full_name}"

    def basic_stats_query(self, full_name: str, col_name: str) -> str:
        q = self.quote(col_name)
        ct = self.cast_text(q)
        return (
            f"SELECT COUNT(DISTINCT {q}), "
            f"SUM(CASE WHEN {q} IS NULL THEN 1 ELSE 0 END), "
            f"MIN({ct}), MAX({ct}) "
            f"FROM {full_name}"
        )

    def numeric_stats_query(self, full_name: str, col_name: str) -> str:
        q = self.quote(col_name)
        cn = self.cast_numeric(q)
        if self.dialect == 'mssql':
            # MSSQL needs OVER() for PERCENTILE_CONT
            return (
                f"SELECT TOP 1 "
                f"AVG({cn}) OVER (), "
                f"PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {cn}) OVER (), "
                f"STDEV({cn}) OVER (), "
                f"PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY {cn}) OVER (), "
                f"PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY {cn}) OVER () "
                f"FROM {full_name} WHERE {q} IS NOT NULL"
            )
        return (
            f"SELECT "
            f"AVG({cn}), "
            f"PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY {cn}), "
            f"STDDEV({cn}), "
            f"PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY {cn}), "
            f"PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY {cn}) "
            f"FROM {full_name} WHERE {q} IS NOT NULL"
        )

    def string_stats_query(self, full_name: str, col_name: str) -> str:
        q = self.quote(col_name)
        sl = self.string_length(q)
        return (
            f"SELECT MIN({sl}), MAX({sl}), AVG({sl}) "  # Oracle: AVG returns NUMBER, fine
            f"FROM {full_name} WHERE {q} IS NOT NULL"
        )

    def categorical_query(self, full_name: str, col_name: str, limit: int = 20) -> str:
        q = self.quote(col_name)
        ct = self.cast_text(q)
        if self.dialect == 'mssql':
            return (
                f"SELECT TOP {limit} {ct}, COUNT(*) as cnt "
                f"FROM {full_name} WHERE {q} IS NOT NULL "
                f"GROUP BY {ct} ORDER BY cnt DESC"
            )
        if self.dialect == 'oracle':
            return (
                f"SELECT * FROM ("
                f"SELECT {ct}, COUNT(*) as cnt "
                f"FROM {full_name} WHERE {q} IS NOT NULL "
                f"GROUP BY {ct} ORDER BY cnt DESC"
                f") WHERE ROWNUM <= {limit}"
            )
        return (
            f"SELECT {ct}, COUNT(*) as cnt "
            f"FROM {full_name} WHERE {q} IS NOT NULL "
            f"GROUP BY {ct} ORDER BY cnt DESC LIMIT {limit}"
        )

    def top_k_query(self, full_name: str, col_name: str, k: int = 10) -> str:
        return self.categorical_query(full_name, col_name, k)

    def sample_values_query(self, full_name: str, col_name: str, n: int = 5) -> str:
        q = self.quote(col_name)
        ct = self.cast_text(q)
        rand = self.random_order()
        if self.dialect == 'mssql':
            return (
                f"SELECT DISTINCT TOP {n} {ct} "
                f"FROM {full_name} WHERE {q} IS NOT NULL ORDER BY {rand}"
            )
        if self.dialect == 'oracle':
            return (
                f"SELECT * FROM ("
                f"SELECT DISTINCT {ct} as val "
                f"FROM {full_name} WHERE {q} IS NOT NULL "
                f"ORDER BY {rand}"
                f") WHERE ROWNUM <= {n}"
            )
        return (
            f"SELECT DISTINCT {ct} "
            f"FROM {full_name} WHERE {q} IS NOT NULL "
            f"ORDER BY {rand} LIMIT {n}"
        )
