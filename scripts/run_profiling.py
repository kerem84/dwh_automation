"""
===========================================================================
ADIM 1.2 — VERİ PROFİLLEME SCRIPTİ
===========================================================================
Metadata çıkarımı (Şablon 01) sonuçlarını kullanarak her tablo ve kolon
üzerinde istatistiksel profilleme yapar.

Çıktı: outputs/02_data_profile.yaml (Şablon 02 formatında)

Kullanım:
    python run_profiling.py --config config.yaml --metadata outputs/01_metadata_raw.yaml

Gereksinimler:
    pip install sqlalchemy psycopg2-binary pyyaml
===========================================================================
"""

import yaml
import argparse
import os
import re
import sys
from datetime import datetime, timezone
from collections import Counter
from sqlalchemy import text

sys.path.insert(0, os.path.dirname(__file__))
from dialect_helpers import DialectHelper, build_url


class DataProfiler:
    """Kaynak veritabanı üzerinde kolon ve tablo seviyesi profilleme yapar."""

    def __init__(self, engine, config: dict, dialect_helper: DialectHelper = None):
        self.engine = engine
        self.config = config
        self.profile_config = config.get('data_profiling', {})
        self.sample_limit = self.profile_config.get('row_sample_limit', 0)
        self.dh = dialect_helper or DialectHelper('postgresql')

    def profile_all(self, metadata: dict) -> dict:
        """Tüm tablolar için profil üret."""
        start_time = datetime.now(timezone.utc)
        tables = metadata.get('tables', [])

        profiled_tables = []
        all_quality_issues = []
        implicit_rels = {'name_based_matches': [], 'value_based_matches': [], 'domain_matches': []}
        errors = []

        for table_meta in tables:
            table_name = table_meta['table_name']
            schema = table_meta.get('schema', 'public')
            print(f"  📊 Profilleniyor: {table_name}...")

            try:
                profile = self._profile_table(table_name, schema, table_meta)
                profiled_tables.append(profile)

                # DQ sorunlarını topla
                issues = self._detect_quality_issues(table_name, profile)
                all_quality_issues.extend(issues)

            except Exception as e:
                errors.append({'table': table_name, 'error': str(e)})
                print(f"    ❌ Hata: {e}")

        # İmplicit ilişki keşfi
        if self.profile_config.get('relationship_discovery', {}).get('name_based', True):
            implicit_rels['name_based_matches'] = self._discover_name_based_relations(profiled_tables)

        if self.profile_config.get('relationship_discovery', {}).get('value_based', False):
            implicit_rels['domain_matches'] = self._discover_domain_matches(profiled_tables)

        end_time = datetime.now(timezone.utc)
        duration = (end_time - start_time).total_seconds()

        return {
            'profiling_metadata': {
                'profiled_at': start_time.isoformat(),
                'source_database': metadata.get('extraction_metadata', {}).get('source_database', ''),
                'profiling_duration_seconds': round(duration, 1),
                'profiler_version': '1.0.0',
                'sampling_applied': self.sample_limit > 0,
                'tables_profiled': len(profiled_tables),
                'columns_profiled': sum(len(t.get('columns', [])) for t in profiled_tables),
                'errors': errors,
            },
            'tables': profiled_tables,
            'implicit_relationships': implicit_rels,
            'data_quality_issues': all_quality_issues,
        }

    def _profile_table(self, table_name: str, schema: str, meta: dict) -> dict:
        """Tek bir tabloyu profille."""
        full_name = f"{schema}.{table_name}" if schema else table_name

        # Tablo seviyesi istatistikler
        table_stats = self._get_table_stats(full_name, table_name)

        # PK analizi
        pk_cols = self._get_pk_columns(meta)
        pk_analysis = self._analyze_pk(full_name, pk_cols) if pk_cols else {}

        # Temporal analiz
        temporal = self._analyze_temporal(full_name, meta)

        # Kolon profilleri
        column_profiles = []
        for col_meta in meta.get('columns', []):
            col_profile = self._profile_column(full_name, col_meta, table_stats.get('exact_row_count', 0))
            column_profiles.append(col_profile)

        return {
            'table_name': table_name,
            'schema': schema,
            'table_stats': table_stats,
            'primary_key_analysis': pk_analysis,
            'temporal_analysis': temporal,
            'columns': column_profiles,
        }

    def _get_table_stats(self, full_name: str, table_name: str = None) -> dict:
        """Tablo seviyesi istatistikler."""
        stats = {}
        with self.engine.connect() as conn:
            result = conn.execute(text(self.dh.count_query(full_name)))
            stats['exact_row_count'] = result.fetchone()[0]

            try:
                q = self.dh.table_size_query(full_name, table_name)
                if q:
                    result = conn.execute(text(q))
                    row = result.fetchone()
                    if row and row[0] is not None:
                        stats['size_on_disk_mb'] = round(float(row[0]), 1)
            except Exception:
                pass

        return stats

    def _profile_column(self, full_name: str, col_meta: dict, total_rows: int) -> dict:
        """Tek bir kolonu profille."""
        col_name = col_meta['column_name']
        data_type = col_meta.get('data_type', '')

        profile = {
            'column_name': col_name,
            'data_type': data_type,
            'total_count': total_rows,
        }

        with self.engine.connect() as conn:
            # Temel istatistikler — tek sorguda topla
            query = self.dh.basic_stats_query(full_name, col_name)
            try:
                result = conn.execute(text(query))
                row = result.fetchone()
                profile['distinct_count'] = row[0]
                profile['null_count'] = row[1]
                profile['null_percentage'] = round(row[1] / total_rows * 100, 2) if total_rows > 0 else 0
                profile['uniqueness_ratio'] = round(row[0] / total_rows, 6) if total_rows > 0 else 0
                profile['min_value'] = row[2]
                profile['max_value'] = row[3]
            except Exception:
                pass

            # Numerik kolonlar için ek istatistikler
            if self._is_numeric_type(data_type):
                self._add_numeric_stats(conn, full_name, col_name, profile)

            # String kolonlar için ek istatistikler
            if self._is_string_type(data_type):
                self._add_string_stats(conn, full_name, col_name, profile, total_rows)

            # Kategorik kolon tespiti ve dağılım
            if profile.get('distinct_count', 0) <= 20 and total_rows > 0:
                self._add_categorical_distribution(conn, full_name, col_name, profile)

            # Top-K değerler
            self._add_top_k_values(conn, full_name, col_name, profile)

            # Örnek değerler
            self._add_sample_values(conn, full_name, col_name, profile)

            # Business key adaylığı analizi
            profile.update(self._analyze_key_candidacy(profile, col_meta))

            # PII tespiti
            pii = self._detect_pii(col_name, data_type, profile)
            if pii:
                profile['pii_detection'] = pii

        return profile

    def _is_numeric_type(self, data_type: str) -> bool:
        numeric_types = ['int', 'bigint', 'smallint', 'numeric', 'decimal', 'float', 'double', 'real']
        return any(t in data_type.lower() for t in numeric_types)

    def _is_string_type(self, data_type: str) -> bool:
        string_types = ['varchar', 'char', 'text', 'character']
        return any(t in data_type.lower() for t in string_types)

    def _add_numeric_stats(self, conn, full_name, col_name, profile):
        """Numerik kolon istatistikleri."""
        try:
            query = self.dh.numeric_stats_query(full_name, col_name)
            result = conn.execute(text(query))
            row = result.fetchone()
            if row[0] is not None:
                profile['mean'] = round(float(row[0]), 2)
                profile['median'] = round(float(row[1]), 2)
                profile['stddev'] = round(float(row[2]), 2)
                profile['percentiles'] = {
                    'p25': round(float(row[3]), 2),
                    'p50': round(float(row[1]), 2),
                    'p75': round(float(row[4]), 2),
                }
        except Exception:
            pass

    def _add_string_stats(self, conn, full_name, col_name, profile, total_rows):
        """String kolon istatistikleri."""
        try:
            query = self.dh.string_stats_query(full_name, col_name)
            result = conn.execute(text(query))
            row = result.fetchone()
            if row[0] is not None:
                profile['min_length'] = row[0]
                profile['max_length'] = row[1]
                profile['avg_length'] = round(float(row[2]), 1)
        except Exception:
            pass

    def _add_categorical_distribution(self, conn, full_name, col_name, profile):
        """Kategorik dagilim."""
        try:
            query = self.dh.categorical_query(full_name, col_name, 20)
            result = conn.execute(text(query))
            total = profile.get('total_count', 1)
            profile['value_distribution'] = [
                {
                    'value': str(row[0]),
                    'count': row[1],
                    'percentage': round(row[1] / total * 100, 1),
                }
                for row in result
            ]
            profile['column_type_guess'] = 'categorical_low_cardinality'
        except Exception:
            pass

    def _add_top_k_values(self, conn, full_name, col_name, profile, k=10):
        """En sik K deger."""
        if profile.get('value_distribution'):
            return
        try:
            query = self.dh.top_k_query(full_name, col_name, k)
            result = conn.execute(text(query))
            profile['top_k_values'] = [
                {'value': str(row[0]), 'count': row[1]}
                for row in result
            ]
        except Exception:
            pass

    def _add_sample_values(self, conn, full_name, col_name, profile, n=5):
        """Rastgele ornek degerler."""
        try:
            query = self.dh.sample_values_query(full_name, col_name, n)
            result = conn.execute(text(query))
            profile['sample_values'] = [str(row[0]) for row in result]
        except Exception:
            pass

    def _analyze_key_candidacy(self, profile: dict, col_meta: dict) -> dict:
        """Business key adaylığı analizi."""
        uniqueness = profile.get('uniqueness_ratio', 0)
        null_pct = profile.get('null_percentage', 100)
        col_name = profile.get('column_name', '')

        is_candidate = uniqueness >= 0.99 and null_pct == 0
        confidence = min(uniqueness, 1.0 - (null_pct / 100))

        # Key tipi tahmini
        key_type = None
        if is_candidate:
            if col_meta.get('is_identity') or col_name.endswith('_id'):
                key_type = 'surrogate'
            elif 'uuid' in col_meta.get('data_type', '').lower():
                key_type = 'natural'
            else:
                key_type = 'natural'

        return {
            'is_candidate_key': is_candidate,
            'candidate_key_confidence': round(confidence, 2),
            'key_type_guess': key_type,
        }

    def _detect_pii(self, col_name: str, data_type: str, profile: dict) -> dict:
        """PII (Kişisel Veri) tespiti — kolon adı ve değer pattern'ine dayalı."""
        pii_patterns = {
            'email_address': {
                'name_patterns': [r'e?mail', r'email_address'],
                'value_indicator': '@',
            },
            'person_name': {
                'name_patterns': [r'full_?name', r'first_?name', r'last_?name',
                                  r'customer_name', r'user_name', r'ad_soyad'],
            },
            'phone_number': {
                'name_patterns': [r'phone', r'mobile', r'tel', r'gsm', r'telefon'],
            },
            'physical_address': {
                'name_patterns': [r'address', r'adres', r'street', r'sokak'],
            },
            'national_id': {
                'name_patterns': [r'tc_?kimlik', r'tckn', r'ssn', r'national_id'],
            },
        }

        for pii_type, patterns in pii_patterns.items():
            for pattern in patterns.get('name_patterns', []):
                if re.search(pattern, col_name, re.IGNORECASE):
                    # Kolon adı eşleşti
                    kvkk_map = {
                        'email_address': 'Kimlik Bilgisi',
                        'person_name': 'Kimlik Bilgisi',
                        'phone_number': 'İletişim Bilgisi',
                        'physical_address': 'İletişim Bilgisi',
                        'national_id': 'Kimlik Bilgisi',
                    }
                    return {
                        'is_pii': True,
                        'pii_type': pii_type,
                        'confidence': 0.95,
                        'detection_method': 'column_name_pattern',
                        'kvkk_category': kvkk_map.get(pii_type),
                    }

        return None

    def _discover_name_based_relations(self, profiled_tables: list) -> list:
        """Kolon adı benzerliğine dayalı implicit ilişki keşfi."""
        # Tüm kolonları topla
        all_columns = []
        for table in profiled_tables:
            for col in table.get('columns', []):
                all_columns.append({
                    'table': table['table_name'],
                    'column': col['column_name'],
                    'distinct': col.get('distinct_count', 0),
                    'total': col.get('total_count', 0),
                })

        # _id ile biten kolonları eşleştir
        matches = []
        id_columns = [c for c in all_columns if c['column'].endswith('_id')]
        for col in id_columns:
            # Aynı adlı kolonları farklı tablolarda ara
            same_name = [c for c in id_columns
                         if c['column'] == col['column'] and c['table'] != col['table']]
            for match in same_name:
                # Daha az benzersiz olan FK tarafıdır
                if col['distinct'] >= match['distinct']:
                    matches.append({
                        'column_a': f"{col['table']}.{col['column']}",
                        'column_b': f"{match['table']}.{match['column']}",
                        'name_similarity': 1.0,
                        'status': 'candidate',
                    })

        return matches

    def _discover_domain_matches(self, profiled_tables: list) -> list:
        """Aynı domain'e ait kolonları tespit et."""
        # Para birimi kolonları
        monetary_cols = []
        status_cols = []

        for table in profiled_tables:
            for col in table.get('columns', []):
                data_type = col.get('data_type', '')
                col_name = col.get('column_name', '')

                if 'numeric' in data_type and any(
                    kw in col_name for kw in ['price', 'total', 'amount', 'cost', 'fee']
                ):
                    monetary_cols.append(f"{table['table_name']}.{col_name}")

                if col.get('column_type_guess') == 'categorical_low_cardinality' and \
                   'status' in col_name:
                    status_cols.append(f"{table['table_name']}.{col_name}")

        matches = []
        if monetary_cols:
            matches.append({
                'domain': 'Para birimi (TRY)',
                'columns': monetary_cols,
                'note': 'Tümü aynı precision/scale kullanmalı',
            })
        if status_cols:
            matches.append({
                'domain': 'Durum/Status alanları',
                'columns': status_cols,
                'note': 'Yaşam döngüsü durum makinesi — SCD Type 2 adayları',
            })

        return matches

    def _detect_quality_issues(self, table_name: str, profile: dict) -> list:
        """Profil verilerinden otomatik DQ sorunu tespiti."""
        issues = []
        issue_counter = 1

        for col in profile.get('columns', []):
            col_name = col.get('column_name', '')

            # Yüksek NULL oranı
            null_pct = col.get('null_percentage', 0)
            if null_pct > 20:
                issues.append({
                    'issue_id': f"DQ-AUTO-{issue_counter:03d}",
                    'severity': 'low',
                    'table': table_name,
                    'column': col_name,
                    'issue_type': 'high_null_rate',
                    'description': f'{col_name} alanında %{null_pct} NULL oranı',
                    'affected_percentage': null_pct,
                })
                issue_counter += 1

            # PII tespiti
            pii = col.get('pii_detection')
            if pii and pii.get('is_pii'):
                issues.append({
                    'issue_id': f"DQ-AUTO-{issue_counter:03d}",
                    'severity': 'info',
                    'table': table_name,
                    'column': col_name,
                    'issue_type': 'pii_detected',
                    'description': f'{col_name} PII olarak tespit edildi: {pii["pii_type"]}',
                    'suggested_fix': 'DW\'da maskeleme veya şifreleme uygula',
                })
                issue_counter += 1

        return issues

    def _get_pk_columns(self, meta: dict) -> list:
        """Metadata'dan PK kolonlarını çıkar."""
        for c in meta.get('constraints', []):
            if c.get('constraint_type') == 'PRIMARY KEY':
                return c.get('columns', [])
        return []

    def _analyze_pk(self, full_name: str, pk_cols: list) -> dict:
        """Primary key analizi."""
        return {
            'pk_columns': pk_cols,
            'is_unique': True,
            'is_sequential': len(pk_cols) == 1,
        }

    def _analyze_temporal(self, full_name: str, meta: dict) -> dict:
        """Temporal ve CDC analizi."""
        cdc_candidates = []
        for col in meta.get('columns', []):
            col_name = col.get('column_name', '')
            if col_name in ('updated_at', 'modified_at', 'last_modified', 'modified_date'):
                cdc_candidates.append({
                    'column': col_name,
                    'recommendation': 'CDC delta kolonu olarak kullanılabilir',
                })
        return {'cdc_column_candidates': cdc_candidates}


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description='Veri profilleme')
    parser.add_argument('--config', required=True, help='Config YAML dosya yolu')
    parser.add_argument('--metadata', required=True, help='Metadata YAML dosya yolu (Şablon 01)')
    parser.add_argument('--output', default=None, help='Çıktı dosya yolu')
    args = parser.parse_args()

    # Config ve metadata oku
    with open(args.config, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    with open(args.metadata, 'r', encoding='utf-8') as f:
        metadata = yaml.safe_load(f)

    output_file = args.output or config['data_profiling']['output_file']
    os.makedirs(os.path.dirname(output_file), exist_ok=True)

    # DB baglantisi
    from sqlalchemy import create_engine
    conn_config = config['source_connection']
    url = build_url(conn_config)
    engine = create_engine(url)
    dh = DialectHelper(conn_config['dialect'])

    # Profilleme
    profiler = DataProfiler(engine, config, dh)
    result = profiler.profile_all(metadata)

    # Kaydet
    with open(output_file, 'w', encoding='utf-8') as f:
        yaml.dump(result, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    print(f"\n✅ Profilleme tamamlandı: {result['profiling_metadata']['tables_profiled']} tablo")
    print(f"   Kalite sorunu: {len(result['data_quality_issues'])} adet")
    print(f"📁 Çıktı: {output_file}")


if __name__ == '__main__':
    main()
