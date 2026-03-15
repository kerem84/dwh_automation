"""
===========================================================================
ADIM 1.1 — METADATA ÇIKARIM SCRIPTİ
===========================================================================
Kaynak veritabanına bağlanıp tüm metadata'yı (DDL, FK, index, constraint)
YAML formatında çıkarır.

Çıktı: outputs/01_metadata_raw.yaml (Şablon 01 formatında)

Kullanım:
    python extract_metadata.py --config config.yaml

Gereksinimler:
    pip install sqlalchemy psycopg2-binary pyyaml
===========================================================================
"""

import yaml
import json
import argparse
import os
import sys
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict
from typing import Optional
from sqlalchemy import text

sys.path.insert(0, os.path.dirname(__file__))
from dialect_helpers import DialectHelper, build_url


# ============================================================================
# VERİ MODELLERİ — Şablon 01 yapısını Python objeleri olarak tanımlar
# ============================================================================

@dataclass
class ColumnMeta:
    """Tek bir kolonun metadata bilgisi."""
    column_name: str
    ordinal_position: int
    data_type: str
    character_maximum_length: Optional[int] = None
    numeric_precision: Optional[int] = None
    numeric_scale: Optional[int] = None
    is_nullable: bool = True
    column_default: Optional[str] = None
    is_identity: bool = False
    identity_generation: Optional[str] = None
    column_comment: str = ""
    is_generated: bool = False


@dataclass
class ConstraintMeta:
    """Tablo kısıtlaması (PK, FK, UNIQUE, CHECK)."""
    constraint_name: str
    constraint_type: str   # PRIMARY KEY | FOREIGN KEY | UNIQUE | CHECK
    columns: list = field(default_factory=list)
    definition: Optional[str] = None  # CHECK constraint için


@dataclass
class IndexMeta:
    """İndeks bilgisi."""
    index_name: str
    columns: list
    is_unique: bool = False
    is_primary: bool = False
    index_type: str = "btree"
    size_mb: Optional[float] = None


@dataclass
class ForeignKeyMeta:
    """Foreign key bilgisi."""
    constraint_name: str
    from_table: Optional[str] = None    # incoming FK'lar için
    to_table: Optional[str] = None      # outgoing FK'lar için
    from_columns: list = field(default_factory=list)
    to_columns: list = field(default_factory=list)
    on_delete: str = "NO ACTION"
    on_update: str = "NO ACTION"


@dataclass
class TriggerMeta:
    """Trigger bilgisi."""
    trigger_name: str
    event: str          # BEFORE INSERT, AFTER UPDATE, vb.
    timing: str         # FOR EACH ROW
    function_name: str
    definition: str = ""


@dataclass
class SequenceMeta:
    """Sequence bilgisi."""
    sequence_name: str
    data_type: str = "bigint"
    current_value: Optional[int] = None
    increment_by: int = 1
    min_value: int = 1
    max_value: Optional[int] = None


@dataclass
class TableMeta:
    """Tek bir tablonun tüm metadata bilgisi."""
    table_name: str
    schema: str
    table_type: str = "BASE TABLE"
    row_count_estimate: int = 0
    size_mb: float = 0.0
    has_primary_key: bool = False
    has_triggers: bool = False
    table_comment: str = ""
    created_at_estimate: Optional[str] = None
    last_vacuum: Optional[str] = None
    last_analyze: Optional[str] = None
    columns: list = field(default_factory=list)
    constraints: list = field(default_factory=list)
    indexes: list = field(default_factory=list)
    foreign_keys_outgoing: list = field(default_factory=list)
    foreign_keys_incoming: list = field(default_factory=list)
    triggers: list = field(default_factory=list)
    sequences: list = field(default_factory=list)


# ============================================================================
# METADATA ÇIKARIM MOTORU
# ============================================================================

class MetadataExtractor:
    """Kaynak veritabanından tüm metadata'yı çıkarır."""

    def __init__(self, connection_config: dict):
        self.config = connection_config
        self.engine = None
        self.inspector = None
        self.dh = DialectHelper(connection_config['dialect'])

    def connect(self):
        """Veritabanına bağlan ve SQLAlchemy inspector oluştur."""
        from sqlalchemy import create_engine, inspect

        dialect = self.config['dialect']
        host = self.config['host']
        port = self.config['port']
        database = self.config['database']

        url = build_url(self.config)
        self.engine = create_engine(url, connect_args=self.config.get('options', {}))
        self.inspector = inspect(self.engine)
        print(f"[OK] Baglanti basarili: {dialect}://{host}:{port}/{database}")

    def extract_all(self, schema: str, include_tables: list = None,
                    exclude_tables: list = None) -> dict:
        """Tüm metadata'yı çıkar ve Şablon 01 formatında döndür."""
        start_time = datetime.now(timezone.utc)

        # Tablo listesini al
        all_tables = self.inspector.get_table_names(schema=schema)
        tables_to_scan = self._filter_tables(all_tables, include_tables, exclude_tables)
        print(f"📋 {len(tables_to_scan)} tablo taranacak: {tables_to_scan}")

        # Her tablo için metadata çıkar
        table_metas = []
        for table_name in tables_to_scan:
            print(f"  🔍 Taranıyor: {table_name}...")
            meta = self._extract_table(table_name, schema)
            table_metas.append(meta)

        # View'ları çıkar
        views = self._extract_views(schema)

        # İlişki grafiği oluştur
        relationship_graph = self._build_relationship_graph(table_metas)

        # Veritabanı genel bilgisi
        db_info = self._extract_database_info(schema, tables_to_scan)

        end_time = datetime.now(timezone.utc)
        duration = (end_time - start_time).total_seconds()

        # Çıktı yapısını oluştur (Şablon 01 formatı)
        output = {
            'extraction_metadata': {
                'extracted_at': start_time.isoformat(),
                'source_database': self.config['database'],
                'source_platform': db_info.get('platform', 'unknown'),
                'source_schema': schema,
                'extraction_duration_seconds': round(duration, 1),
                'extractor_version': '1.0.0',
            },
            'database_info': db_info,
            'tables': [self._table_to_dict(t) for t in table_metas],
            'views': views,
            'relationship_graph': relationship_graph,
        }

        return output

    def _filter_tables(self, all_tables, include, exclude):
        """Tablo filtreleme."""
        import re
        tables = all_tables if not include else [t for t in all_tables if t in include]
        if exclude:
            exclude_patterns = [re.compile(p) for p in exclude if '*' in p or '^' in p]
            exclude_exact = [p for p in exclude if '*' not in p and '^' not in p]
            tables = [
                t for t in tables
                if t not in exclude_exact and not any(p.match(t) for p in exclude_patterns)
            ]
        return sorted(tables)

    def _extract_table(self, table_name: str, schema: str) -> TableMeta:
        """Tek bir tablonun tüm metadata'sını çıkar."""
        meta = TableMeta(table_name=table_name, schema=schema)

        # Kolonlar
        columns = self.inspector.get_columns(table_name, schema=schema)
        for i, col in enumerate(columns, 1):
            meta.columns.append(ColumnMeta(
                column_name=col['name'],
                ordinal_position=i,
                data_type=str(col['type']),
                is_nullable=col.get('nullable', True),
                column_default=str(col['default']) if col.get('default') else None,
                column_comment=col.get('comment', '') or '',
            ))

        # Primary key
        pk = self.inspector.get_pk_constraint(table_name, schema=schema)
        if pk and pk.get('constrained_columns'):
            meta.has_primary_key = True
            meta.constraints.append(ConstraintMeta(
                constraint_name=pk.get('name', f'{table_name}_pkey'),
                constraint_type='PRIMARY KEY',
                columns=pk['constrained_columns'],
            ))

        # Foreign keys (outgoing)
        fks = self.inspector.get_foreign_keys(table_name, schema=schema)
        for fk in fks:
            meta.foreign_keys_outgoing.append(ForeignKeyMeta(
                constraint_name=fk.get('name', ''),
                to_table=fk['referred_table'],
                from_columns=fk['constrained_columns'],
                to_columns=fk['referred_columns'],
            ))

        # Indexes
        indexes = self.inspector.get_indexes(table_name, schema=schema)
        for idx in indexes:
            meta.indexes.append(IndexMeta(
                index_name=idx['name'],
                columns=idx['column_names'],
                is_unique=idx.get('unique', False),
            ))

        # Unique constraints (not supported by all dialects)
        try:
            uniques = self.inspector.get_unique_constraints(table_name, schema=schema)
            for uc in uniques:
                meta.constraints.append(ConstraintMeta(
                    constraint_name=uc.get('name', ''),
                    constraint_type='UNIQUE',
                    columns=uc['column_names'],
                ))
        except (NotImplementedError, Exception):
            pass

        # Check constraints (DB'ye özel)
        try:
            checks = self.inspector.get_check_constraints(table_name, schema=schema)
            for cc in checks:
                meta.constraints.append(ConstraintMeta(
                    constraint_name=cc.get('name', ''),
                    constraint_type='CHECK',
                    definition=cc.get('sqltext', ''),
                ))
        except Exception:
            pass  # Tüm DB'ler desteklemiyor

        # Satir sayisi tahmini (dialect-aware)
        try:
            with self.engine.connect() as conn:
                q = self.dh.row_estimate_query(table_name, schema)
                result = conn.execute(text(q))
                row = result.fetchone()
                if row and row[0] is not None:
                    meta.row_count_estimate = max(0, int(row[0]))
        except Exception:
            pass

        return meta

    def _extract_views(self, schema: str) -> list:
        """View'ları çıkar."""
        views = []
        try:
            view_names = self.inspector.get_view_names(schema=schema)
            for vn in view_names:
                view_def = self.inspector.get_view_definition(vn, schema=schema)
                columns = self.inspector.get_columns(vn, schema=schema)
                views.append({
                    'view_name': vn,
                    'schema': schema,
                    'definition': view_def or '',
                    'columns': [
                        {'column_name': c['name'], 'data_type': str(c['type'])}
                        for c in columns
                    ],
                })
        except Exception:
            pass
        return views

    def _extract_database_info(self, schema: str, tables: list) -> dict:
        """Veritabanı genel bilgisi."""
        info = {
            'name': self.config['database'],
            'platform': self.config['dialect'].title(),
            'total_schemas': 1,
            'total_tables': len(tables),
        }
        # Platform versiyonu (dialect-aware)
        try:
            with self.engine.connect() as conn:
                result = conn.execute(text(self.dh.version_query()))
                info['version'] = result.fetchone()[0]
        except Exception:
            pass
        return info

    def _build_relationship_graph(self, table_metas: list) -> dict:
        """FK tabanlı ilişki grafiği oluştur."""
        edges = []
        for meta in table_metas:
            for fk in meta.foreign_keys_outgoing:
                for fc, tc in zip(fk.from_columns, fk.to_columns):
                    edges.append({
                        'from': f"{meta.table_name}.{fc}",
                        'to': f"{fk.to_table}.{tc}",
                        'type': 'FK',
                    })
        return {'edges': edges}

    def _table_to_dict(self, meta: TableMeta) -> dict:
        """TableMeta objesini YAML-uyumlu dict'e çevir."""
        d = asdict(meta)
        # None değerleri temizle
        d['columns'] = [
            {k: v for k, v in col.items() if v is not None}
            for col in d['columns']
        ]
        return d


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description='Kaynak DB metadata çıkarımı')
    parser.add_argument('--config', required=True, help='Config YAML dosya yolu')
    parser.add_argument('--output', default=None, help='Çıktı dosya yolu (opsiyonel)')
    args = parser.parse_args()

    # Config oku
    with open(args.config, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)

    conn_config = config['source_connection']
    scope = config.get('scope', {})
    output_file = args.output or config['metadata_extraction']['output_file']

    # Çıktı klasörünü oluştur
    os.makedirs(os.path.dirname(output_file), exist_ok=True)

    # Metadata çıkar
    extractor = MetadataExtractor(conn_config)
    extractor.connect()

    result = extractor.extract_all(
        schema=conn_config.get('schema', 'public'),
        include_tables=scope.get('include_tables') or None,
        exclude_tables=scope.get('exclude_tables') or None,
    )

    # YAML olarak kaydet
    with open(output_file, 'w', encoding='utf-8') as f:
        yaml.dump(result, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    table_count = len(result['tables'])
    col_count = sum(len(t['columns']) for t in result['tables'])
    print(f"\n✅ Metadata çıkarıldı: {table_count} tablo, {col_count} kolon")
    print(f"📁 Çıktı: {output_file}")


if __name__ == '__main__':
    main()
