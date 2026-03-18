"""
===========================================================================
ADIM 1.4 — MAPPING EXCEL ÜRETİCİ
===========================================================================
Semantik katalog (Şablon 03) çıktısından Entity-Level ve Attribute-Level
mapping Excel dosyası üretir.

Çıktı: outputs/06_mapping.xlsx (iki sheet)

Kullanım:
    python generate_mapping_excel.py \
        --config config.yaml \
        --catalog outputs/03_semantic_catalog.yaml \
        --output outputs/06_mapping.xlsx \
        --modul YOLCU

Gereksinimler:
    pip install openpyxl pyyaml
===========================================================================
"""

import re
import yaml
import argparse
import os
import logging
from typing import Optional

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

# ============================================================================
# DEFAULT CONFIG
# ============================================================================

DEFAULT_MAPPING_CONFIG = {
    'modul': '',
    'target_schema': 'dwh',
    'naming_convention': {
        'table_prefixes': {
            'hub': 'h_',
            'link': 'l_',
            'satellite': 's_',
            'fact': 'f_',
            'dimension': 'd_',
            'default': 'f_',
        },
        'column_case': 'snake_case',
    },
    'surrogate_key': {
        'name': '{table}_id',
        'description': 'Surrogate Key',
        'master_detail': 'Master',
    },
    'generated_metadata_columns': [
        {'name': 'yukleme_tarihi', 'description': 'ETL Yukleme Tarihi'},
        {'name': 'yukleyen', 'description': 'Yukleyen Proses/Kullanici'},
        {'name': 'guncelleme_tarihi', 'description': 'Son Guncelleme Tarihi'},
        {'name': 'guncelleyen', 'description': 'Guncelleyen Proses/Kullanici'},
        {'name': 'kaynak_tablo', 'description': 'Kaynak Tablo Adi'},
    ],
    'output_file': 'outputs/06_mapping.xlsx',
}


DIALECT_MAP = {
    'postgresql': 'PostgreSQL',
    'mssql': 'SQL Server',
    'oracle': 'Oracle',
    'mysql': 'MySQL',
}


# ============================================================================
# NAMING CONVENTION
# ============================================================================

class NamingConvention:
    """Target tablo ve kolon adı üretimi."""

    def __init__(self, config: dict):
        nc = config.get('naming_convention', {})
        self.table_prefixes = nc.get('table_prefixes', DEFAULT_MAPPING_CONFIG['naming_convention']['table_prefixes'])
        self.column_case = nc.get('column_case', 'snake_case')
        self.sk_config = config.get('surrogate_key', DEFAULT_MAPPING_CONFIG['surrogate_key'])

    @staticmethod
    def to_snake_case(name: str) -> str:
        """CamelCase/PascalCase → snake_case. Zaten snake_case ise aynen döner."""
        s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', name)
        s = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s)
        return s.lower()

    def detect_dv_type(self, dw_mapping: Optional[dict]) -> str:
        """DW mapping'den DV2 türünü belirle (heuristic matching)."""
        if not dw_mapping:
            return 'default'

        # Standart anahtarlar
        if dw_mapping.get('hub'):
            return 'hub'
        if dw_mapping.get('links'):
            return 'link'
        if dw_mapping.get('satellites'):
            return 'satellite'

        # entity_type alanı
        entity_type = str(dw_mapping.get('entity_type', '')).lower()
        if 'hub' in entity_type:
            return 'hub'
        if 'link' in entity_type:
            return 'link'
        if 'satellite' in entity_type or 'sat' in entity_type:
            return 'satellite'

        # Anahtar adlarında hub/link/sat arama
        keys_lower = ' '.join(str(k).lower() for k in dw_mapping.keys())
        if 'hub' in keys_lower:
            return 'hub'
        if 'link' in keys_lower:
            return 'link'
        if 'sat' in keys_lower:
            return 'satellite'

        return 'default'

    def target_table_name(self, source_table: str, dw_mapping: Optional[dict]) -> str:
        """Kaynak tablo adından target tablo adı üret."""
        dv_type = self.detect_dv_type(dw_mapping)
        if dv_type == 'default' and dw_mapping:
            logger.warning(f"  ⚠️ '{source_table}': dw_mapping mevcut ama DV2 türü belirlenemedi, default prefix kullanılıyor")
        prefix = self.table_prefixes.get(dv_type, self.table_prefixes.get('default', 'f_'))
        base = self.to_snake_case(source_table)
        return f"{prefix}{base}"

    def target_column_name(self, source_column: str) -> str:
        """Kaynak kolon adından target kolon adı üret."""
        if self.column_case == 'as_is':
            return source_column
        return self.to_snake_case(source_column)

    def surrogate_key_name(self, target_table: str) -> str:
        """Target tablo adından surrogate key adı üret."""
        return self.resolve_placeholder(self.sk_config['name'], target_table)

    def resolve_placeholder(self, pattern: str, target_table: str) -> str:
        """'{table}' placeholder'ını prefix'siz tablo adıyla değiştir."""
        base = target_table
        for prefix in self.table_prefixes.values():
            if base.startswith(prefix):
                base = base[len(prefix):]
                break
        return pattern.replace('{table}', base)

    @staticmethod
    def dialect_to_source_system(dialect: str) -> str:
        """Config dialect → okunabilir Source System adı."""
        return DIALECT_MAP.get(dialect.lower(), dialect)


# ============================================================================
# MAPPING GENERATOR
# ============================================================================

class MappingGenerator:
    """Semantic catalog YAML'ından entity ve attribute satırları üretir."""

    def __init__(self, config: dict, catalog: dict):
        self.catalog = catalog
        self.full_config = config

        mc = config.get('mapping_excel', DEFAULT_MAPPING_CONFIG)
        self.modul = mc.get('modul', '')
        self.target_schema = mc.get('target_schema', 'dwh')
        self.nc = NamingConvention(mc)

        sc = config.get('source_connection', {})
        self.source_system = NamingConvention.dialect_to_source_system(sc.get('dialect', ''))
        self.source_db = sc.get('database', '')
        self.source_schema = sc.get('schema', '')

        self.sk_config = mc.get('surrogate_key', DEFAULT_MAPPING_CONFIG['surrogate_key'])
        self.audit_columns = mc.get('generated_metadata_columns', DEFAULT_MAPPING_CONFIG['generated_metadata_columns'])

    @staticmethod
    def first_sentence(text: str) -> str:
        """Metnin ilk cümlesini döndürür."""
        if not text:
            return ''
        match = re.match(r'^(.*?[.!?])', text)
        return match.group(1).strip() if match else text.strip()

    def generate_entity_rows(self) -> list[dict]:
        """Entity-Level (Source-DWH) sheet satırları."""
        rows = []
        for table in self.catalog.get('tables', []):
            table_name = table.get('table_name', '')
            dw_mapping = table.get('dw_mapping', {})
            target_name = self.nc.target_table_name(table_name, dw_mapping)
            logical_name = self.first_sentence(table.get('business_description', ''))

            rows.append({
                'Target Schema': self.target_schema,
                'Target Physical Name': target_name,
                'Target Logical Name': logical_name,
                'Source System': self.source_system,
                'Source Db': self.source_db,
                'Source Schema': self.source_schema,
                'Source Table': table_name,
                'Modul': self.modul,
            })
        return rows

    def generate_attribute_rows(self) -> list[dict]:
        """Attribute-Level Mapping sheet satırları."""
        rows = []
        for table in self.catalog.get('tables', []):
            table_name = table.get('table_name', '')
            dw_mapping = table.get('dw_mapping', {})
            target_table = self.nc.target_table_name(table_name, dw_mapping)
            logical_name = self.first_sentence(table.get('business_description', ''))

            # 1) Surrogate key satırı (en başta)
            sk_name = self.nc.surrogate_key_name(target_table)
            rows.append(self._make_attr_row(
                source_schema=self.source_schema,
                source_table=table_name,
                source_attribute='[generated]',
                target_table=target_table,
                target_attribute=sk_name,
                target_logical_name=logical_name,
                target_schema=self.target_schema,
                master_detail=self.sk_config.get('master_detail', 'Master'),
            ))

            # 2) Kaynak kolonlar
            for col in table.get('columns', []):
                col_name = col.get('column_name', '')
                if not col_name:
                    logger.warning(f"  ⚠️ '{table_name}': boş kolon adı atlandı")
                    continue
                rows.append(self._make_attr_row(
                    source_schema=self.source_schema,
                    source_table=table_name,
                    source_attribute=col_name,
                    target_table=target_table,
                    target_attribute=self.nc.target_column_name(col_name),
                ))

            # 3) Audit/metadata satırları (en sonda)
            for audit_col in self.audit_columns:
                audit_name = self.nc.resolve_placeholder(audit_col['name'], target_table)
                rows.append(self._make_attr_row(
                    source_schema='',
                    source_table='',
                    source_attribute='[generated]',
                    target_table=target_table,
                    target_attribute=audit_name,
                ))

        return rows

    def _make_attr_row(self, *, source_schema: str, source_table: str,
                       source_attribute: str, target_table: str,
                       target_attribute: str, target_logical_name: str = '',
                       target_schema: str = '', master_detail: str = '') -> dict:
        return {
            'Source System': self.source_system,
            'Source System.1': '',
            'Source Db': self.source_db,
            'Source Schema': source_schema,
            'Source Table': source_table,
            'Master/Detail': master_detail,
            'Target Schema': target_schema,
            'Source Attribute': source_attribute,
            'Target Physical Name': target_table,
            'Target Logical Name': target_logical_name,
            'Target Attribute': target_attribute,
            'Schema Code': '',
            'Modul': self.modul,
            'Kullanim Senaryosu': '',
            'Senaryo Adimi': '',
        }


# ============================================================================
# EXCEL WRITER
# ============================================================================

class ExcelWriter:
    """openpyxl ile mapping Excel dosyası oluşturur."""

    ENTITY_HEADERS = [
        'Target Schema', 'Target Physical Name', 'Target Logical Name',
        'Source System', 'Source Db', 'Source Schema', 'Source Table', 'Modul',
    ]

    ATTRIBUTE_HEADERS = [
        'Source System', 'Source System.1', 'Source Db', 'Source Schema',
        'Source Table', 'Master/Detail', 'Target Schema', 'Source Attribute',
        'Target Physical Name', 'Target Logical Name', 'Target Attribute',
        'Schema Code', 'Modul', 'Kullanim Senaryosu', 'Senaryo Adimi',
    ]

    @classmethod
    def write(cls, output_path: str, entity_rows: list[dict],
              attribute_rows: list[dict]) -> None:
        """İki sheet'li Excel dosyası yaz."""
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = Workbook()

        # Sheet 1: Source-DWH
        ws1 = wb.active
        ws1.title = 'Source-DWH'
        cls._write_sheet(ws1, cls.ENTITY_HEADERS, entity_rows)

        # Sheet 2: Attribute_Level_Mapping
        ws2 = wb.create_sheet('Attribute_Level_Mapping')
        cls._write_sheet(ws2, cls.ATTRIBUTE_HEADERS, attribute_rows)

        os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else '.', exist_ok=True)
        wb.save(output_path)
        wb.close()

    @classmethod
    def _write_sheet(cls, ws, headers: list[str], rows: list[dict]) -> None:
        """Tek bir sheet'e header + veri yaz, styling uygula."""
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter

        header_font = Font(bold=True, color='FFFFFF', size=11)
        header_fill = PatternFill(start_color='2F5496', end_color='2F5496', fill_type='solid')
        header_align = Alignment(horizontal='center', vertical='center', wrap_text=True)

        # Header satırı
        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align

        # Veri satırları
        for row_idx, row_data in enumerate(rows, 2):
            for col_idx, header in enumerate(headers, 1):
                ws.cell(row=row_idx, column=col_idx, value=row_data.get(header, ''))

        # Auto-filter
        if rows:
            last_col = get_column_letter(len(headers))
            ws.auto_filter.ref = f'A1:{last_col}{len(rows) + 1}'

        # Freeze panes (ilk satır)
        ws.freeze_panes = 'A2'

        # Column width (içeriğe göre)
        for col_idx, header in enumerate(headers, 1):
            max_len = len(header)
            for row_idx in range(2, min(len(rows) + 2, 52)):
                val = str(ws.cell(row=row_idx, column=col_idx).value or '')
                max_len = max(max_len, len(val))
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 3, 50)


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description='Semantic catalog → Mapping Excel üretimi')
    parser.add_argument('--config', required=True, help='Config YAML')
    parser.add_argument('--catalog', required=True, help='Semantic catalog YAML (Şablon 03)')
    parser.add_argument('--output', default=None, help='Çıktı Excel dosya yolu')
    parser.add_argument('--modul', default=None, help='Modul adı (config değerini override eder)')
    args = parser.parse_args()

    with open(args.config, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    with open(args.catalog, 'r', encoding='utf-8') as f:
        catalog = yaml.safe_load(f)

    # Modul override
    if args.modul:
        config.setdefault('mapping_excel', {})['modul'] = args.modul

    mc = config.get('mapping_excel', DEFAULT_MAPPING_CONFIG)
    output_file = args.output or mc.get('output_file', DEFAULT_MAPPING_CONFIG['output_file'])

    generator = MappingGenerator(config, catalog)
    entity_rows = generator.generate_entity_rows()
    attribute_rows = generator.generate_attribute_rows()

    ExcelWriter.write(output_file, entity_rows, attribute_rows)

    print(f"\nMapping Excel uretildi [OK]")
    print(f"   Entity satiri: {len(entity_rows)}")
    print(f"   Attribute satiri: {len(attribute_rows)}")
    print(f"Cikti: {output_file}")


if __name__ == '__main__':
    main()
