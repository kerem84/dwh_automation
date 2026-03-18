"""
Stage 4 — Mapping Excel Export testleri.
"""
import pytest
import sys
import os
import yaml
import tempfile
import subprocess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from generate_mapping_excel import NamingConvention, MappingGenerator, ExcelWriter
from openpyxl import load_workbook


NC_CONFIG = {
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
}


class TestNamingConvention:
    def setup_method(self):
        self.nc = NamingConvention(NC_CONFIG)

    def test_to_snake_case_camel(self):
        assert self.nc.to_snake_case('creationTime') == 'creation_time'

    def test_to_snake_case_already_snake(self):
        assert self.nc.to_snake_case('creation_time') == 'creation_time'

    def test_to_snake_case_pascal(self):
        assert self.nc.to_snake_case('CreationTime') == 'creation_time'

    def test_to_snake_case_uppercase_acronym(self):
        assert self.nc.to_snake_case('HTMLParser') == 'html_parser'

    def test_target_table_name_with_hub(self):
        dw_mapping = {'hub': {'hub_name': 'HUB_CUSTOMER'}}
        assert self.nc.target_table_name('customers', dw_mapping) == 'h_customers'

    def test_target_table_name_with_link(self):
        dw_mapping = {'links': [{'link_name': 'LINK_ORDER_CUSTOMER'}]}
        assert self.nc.target_table_name('order_customer', dw_mapping) == 'l_order_customer'

    def test_target_table_name_with_satellite(self):
        dw_mapping = {'satellites': [{'satellite_name': 'SAT_X'}]}
        assert self.nc.target_table_name('details', dw_mapping) == 's_details'

    def test_target_table_name_default_prefix(self):
        assert self.nc.target_table_name('orders', {}) == 'f_orders'

    def test_target_table_name_no_dw_mapping(self):
        assert self.nc.target_table_name('orders', None) == 'f_orders'

    def test_target_table_name_camel_case_source(self):
        assert self.nc.target_table_name('OrderItems', {}) == 'f_order_items'

    def test_target_column_name_snake_case(self):
        assert self.nc.target_column_name('creationTime') == 'creation_time'

    def test_target_column_name_as_is(self):
        nc = NamingConvention({
            **NC_CONFIG,
            'naming_convention': {**NC_CONFIG['naming_convention'], 'column_case': 'as_is'},
        })
        assert nc.target_column_name('creationTime') == 'creationTime'

    def test_surrogate_key_name(self):
        assert self.nc.surrogate_key_name('h_customer') == 'customer_id'

    def test_surrogate_key_name_no_prefix(self):
        assert self.nc.surrogate_key_name('orders') == 'orders_id'

    def test_resolve_table_placeholder(self):
        assert self.nc.resolve_placeholder('{table}_id', 'h_customer') == 'customer_id'
        assert self.nc.resolve_placeholder('{table}_id', 'f_reservation') == 'reservation_id'

    def test_detect_dv_type_hub_with_satellites(self):
        dw = {'hub': {'hub_name': 'HUB_X'}, 'satellites': [{'satellite_name': 'SAT_X'}]}
        assert self.nc.detect_dv_type(dw) == 'hub'

    def test_detect_dv_type_link_only(self):
        dw = {'links': [{'link_name': 'LINK_X'}]}
        assert self.nc.detect_dv_type(dw) == 'link'

    def test_detect_dv_type_empty(self):
        assert self.nc.detect_dv_type({}) == 'default'

    def test_detect_dv_type_entity_type_field(self):
        dw = {'entity_type': 'Hub', 'hub_name': 'HUB_EMPLOYEE'}
        assert self.nc.detect_dv_type(dw) == 'hub'

    def test_detect_dv_type_key_name_heuristic(self):
        dw = {'hub_order': {'business_key': 'id'}, 'link_customer_order': {}}
        assert self.nc.detect_dv_type(dw) == 'hub'

    def test_detect_dv_type_none(self):
        assert self.nc.detect_dv_type(None) == 'default'

    def test_dialect_to_source_system(self):
        assert NamingConvention.dialect_to_source_system('postgresql') == 'PostgreSQL'
        assert NamingConvention.dialect_to_source_system('mssql') == 'SQL Server'
        assert NamingConvention.dialect_to_source_system('oracle') == 'Oracle'
        assert NamingConvention.dialect_to_source_system('mysql') == 'MySQL'
        assert NamingConvention.dialect_to_source_system('snowflake') == 'snowflake'


# Minimal semantic catalog fixture
SAMPLE_CATALOG = {
    'catalog_metadata': {
        'source_database': 'testdb',
    },
    'tables': [
        {
            'table_name': 'customers',
            'business_description': 'Müşteri tablosu. Tüm müşteri bilgilerini içerir.',
            'columns': [
                {'column_name': 'id', 'semantic_type': 'surrogate_key'},
                {'column_name': 'email', 'semantic_type': 'business_key'},
                {'column_name': 'firstName', 'semantic_type': 'descriptive_attribute'},
            ],
            'dw_mapping': {
                'hub': {'hub_name': 'HUB_CUSTOMER'},
                'satellites': [{'satellite_name': 'SAT_CUSTOMER'}],
            },
        },
        {
            'table_name': 'orders',
            'business_description': 'Sipariş tablosu.',
            'columns': [
                {'column_name': 'id', 'semantic_type': 'surrogate_key'},
                {'column_name': 'orderDate', 'semantic_type': 'event_timestamp'},
            ],
            'dw_mapping': {},
        },
    ],
}

SAMPLE_CONFIG = {
    'source_connection': {
        'dialect': 'postgresql',
        'database': 'testdb',
        'schema': 'public',
    },
    'mapping_excel': {
        'modul': 'TEST',
        'target_schema': 'dwh',
        **NC_CONFIG,
        'generated_metadata_columns': [
            {'name': 'yukleme_tarihi', 'description': 'ETL Yukleme Tarihi'},
            {'name': 'yukleyen', 'description': 'Yukleyen Proses/Kullanici'},
            {'name': 'guncelleme_tarihi', 'description': 'Son Guncelleme Tarihi'},
            {'name': 'guncelleyen', 'description': 'Guncelleyen Proses/Kullanici'},
            {'name': 'kaynak_tablo', 'description': 'Kaynak Tablo Adi'},
        ],
    },
}


class TestMappingGenerator:
    def setup_method(self):
        self.gen = MappingGenerator(SAMPLE_CONFIG, SAMPLE_CATALOG)

    def test_entity_rows_count(self):
        rows = self.gen.generate_entity_rows()
        assert len(rows) == 2

    def test_entity_row_columns(self):
        rows = self.gen.generate_entity_rows()
        row = rows[0]
        assert row['Target Schema'] == 'dwh'
        assert row['Target Physical Name'] == 'h_customers'
        assert row['Target Logical Name'] == 'Müşteri tablosu.'
        assert row['Source System'] == 'PostgreSQL'
        assert row['Source Db'] == 'testdb'
        assert row['Source Schema'] == 'public'
        assert row['Source Table'] == 'customers'
        assert row['Modul'] == 'TEST'

    def test_entity_row_default_prefix(self):
        rows = self.gen.generate_entity_rows()
        assert rows[1]['Target Physical Name'] == 'f_orders'

    def test_attribute_rows_structure(self):
        rows = self.gen.generate_attribute_rows()
        # customers: 1 SK + 3 cols + 5 audit = 9
        # orders: 1 SK + 2 cols + 5 audit = 8
        assert len(rows) == 17

    def test_attribute_surrogate_key_first(self):
        rows = self.gen.generate_attribute_rows()
        first = rows[0]
        assert first['Source Attribute'] == '[generated]'
        assert first['Target Attribute'] == 'customers_id'
        assert first['Master/Detail'] == 'Master'
        assert first['Target Schema'] == 'dwh'
        assert first['Target Logical Name'] == 'Müşteri tablosu.'

    def test_attribute_source_columns(self):
        rows = self.gen.generate_attribute_rows()
        src_rows = [r for r in rows[:4] if r['Source Attribute'] != '[generated]']
        assert len(src_rows) == 3
        assert src_rows[0]['Source Attribute'] == 'id'
        assert src_rows[0]['Target Attribute'] == 'id'
        assert src_rows[2]['Source Attribute'] == 'firstName'
        assert src_rows[2]['Target Attribute'] == 'first_name'

    def test_attribute_audit_rows_at_end(self):
        rows = self.gen.generate_attribute_rows()
        audit_rows = rows[4:9]
        assert all(r['Source Attribute'] == '[generated]' for r in audit_rows)
        assert audit_rows[0]['Target Attribute'] == 'yukleme_tarihi'
        assert audit_rows[4]['Target Attribute'] == 'kaynak_tablo'
        assert all(r['Source Schema'] == '' for r in audit_rows)
        assert all(r['Source Table'] == '' for r in audit_rows)

    def test_attribute_second_entity_sk(self):
        rows = self.gen.generate_attribute_rows()
        orders_sk = rows[9]
        assert orders_sk['Source Attribute'] == '[generated]'
        assert orders_sk['Target Attribute'] == 'orders_id'
        assert orders_sk['Target Physical Name'] == 'f_orders'

    def test_logical_name_first_sentence(self):
        rows = self.gen.generate_entity_rows()
        assert rows[0]['Target Logical Name'] == 'Müşteri tablosu.'

    def test_modul_from_config(self):
        rows = self.gen.generate_entity_rows()
        assert all(r['Modul'] == 'TEST' for r in rows)

    def test_empty_columns_skipped(self):
        catalog = {
            'catalog_metadata': {},
            'tables': [{
                'table_name': 't1',
                'business_description': 'Test.',
                'columns': [
                    {'column_name': '', 'semantic_type': 'x'},
                    {'column_name': 'valid_col', 'semantic_type': 'y'},
                ],
                'dw_mapping': {},
            }],
        }
        gen = MappingGenerator(SAMPLE_CONFIG, catalog)
        rows = gen.generate_attribute_rows()
        source_attrs = [r['Source Attribute'] for r in rows if r['Source Attribute'] not in ('[generated]', '')]
        assert 'valid_col' in source_attrs
        assert '' not in source_attrs


class TestExcelWriter:
    def setup_method(self):
        self.gen = MappingGenerator(SAMPLE_CONFIG, SAMPLE_CATALOG)
        self.entity_rows = self.gen.generate_entity_rows()
        self.attr_rows = self.gen.generate_attribute_rows()

    def test_creates_file(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            assert os.path.exists(path)
        finally:
            os.unlink(path)

    def test_sheet_names(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            assert wb.sheetnames == ['Source-DWH', 'Attribute_Level_Mapping']
            wb.close()
        finally:
            os.unlink(path)

    def test_entity_sheet_headers(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            ws = wb['Source-DWH']
            headers = [cell.value for cell in ws[1]]
            assert headers == [
                'Target Schema', 'Target Physical Name', 'Target Logical Name',
                'Source System', 'Source Db', 'Source Schema', 'Source Table', 'Modul',
            ]
            wb.close()
        finally:
            os.unlink(path)

    def test_attribute_sheet_headers(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            ws = wb['Attribute_Level_Mapping']
            headers = [cell.value for cell in ws[1]]
            assert headers == [
                'Source System', 'Source System.1', 'Source Db', 'Source Schema',
                'Source Table', 'Master/Detail', 'Target Schema', 'Source Attribute',
                'Target Physical Name', 'Target Logical Name', 'Target Attribute',
                'Schema Code', 'Modul', 'Kullanim Senaryosu', 'Senaryo Adimi',
            ]
            wb.close()
        finally:
            os.unlink(path)

    def test_entity_row_count(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            ws = wb['Source-DWH']
            assert ws.max_row == 3
            wb.close()
        finally:
            os.unlink(path)

    def test_attribute_row_count(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            ws = wb['Attribute_Level_Mapping']
            assert ws.max_row == 18
            wb.close()
        finally:
            os.unlink(path)

    def test_header_style_bold(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            ws = wb['Source-DWH']
            assert ws.cell(1, 1).font.bold is True
            wb.close()
        finally:
            os.unlink(path)

    def test_freeze_panes(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            assert wb['Source-DWH'].freeze_panes == 'A2'
            assert wb['Attribute_Level_Mapping'].freeze_panes == 'A2'
            wb.close()
        finally:
            os.unlink(path)

    def test_auto_filter(self):
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, self.entity_rows, self.attr_rows)
            wb = load_workbook(path)
            assert wb['Source-DWH'].auto_filter.ref is not None
            assert wb['Attribute_Level_Mapping'].auto_filter.ref is not None
            wb.close()
        finally:
            os.unlink(path)


class TestCLI:
    def _write_yaml(self, path, data):
        with open(path, 'w', encoding='utf-8') as f:
            yaml.dump(data, f, allow_unicode=True)

    def test_cli_produces_excel(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, 'config.yaml')
            catalog_path = os.path.join(tmpdir, 'catalog.yaml')
            output_path = os.path.join(tmpdir, 'output.xlsx')

            self._write_yaml(config_path, SAMPLE_CONFIG)
            self._write_yaml(catalog_path, SAMPLE_CATALOG)

            result = subprocess.run(
                [
                    sys.executable, 'scripts/generate_mapping_excel.py',
                    '--config', config_path,
                    '--catalog', catalog_path,
                    '--output', output_path,
                ],
                capture_output=True, text=True, cwd=os.path.join(os.path.dirname(__file__), '..', '..'),
            )
            assert result.returncode == 0, f"STDERR: {result.stderr}"
            assert os.path.exists(output_path)

    def test_cli_modul_override(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = os.path.join(tmpdir, 'config.yaml')
            catalog_path = os.path.join(tmpdir, 'catalog.yaml')
            output_path = os.path.join(tmpdir, 'output.xlsx')

            self._write_yaml(config_path, SAMPLE_CONFIG)
            self._write_yaml(catalog_path, SAMPLE_CATALOG)

            subprocess.run(
                [
                    sys.executable, 'scripts/generate_mapping_excel.py',
                    '--config', config_path,
                    '--catalog', catalog_path,
                    '--output', output_path,
                    '--modul', 'OVERRIDE_MOD',
                ],
                capture_output=True, text=True, cwd=os.path.join(os.path.dirname(__file__), '..', '..'),
            )

            wb = load_workbook(output_path)
            ws = wb['Source-DWH']
            assert ws.cell(2, 8).value == 'OVERRIDE_MOD'
            wb.close()


class TestIntegration:
    def test_with_real_semantic_catalog(self):
        """Gerçek multi-agent semantic catalog çıktısı ile test."""
        catalog_path = os.path.join(
            os.path.dirname(__file__), '..', '..', 'tests', 'outputs',
            'pg_03_semantic_catalog_agents.yaml',
        )
        if not os.path.exists(catalog_path):
            pytest.skip('Real semantic catalog not available')

        with open(catalog_path, 'r', encoding='utf-8') as f:
            catalog = yaml.safe_load(f)

        config = {
            'source_connection': {
                'dialect': 'postgresql',
                'database': 'mockdb',
                'schema': 'public',
            },
            'mapping_excel': {
                'modul': 'ECOMMERCE',
                'target_schema': 'dwh',
                'naming_convention': NC_CONFIG['naming_convention'],
                'surrogate_key': NC_CONFIG['surrogate_key'],
                'generated_metadata_columns': [
                    {'name': 'yukleme_tarihi', 'description': 'ETL Yukleme Tarihi'},
                    {'name': 'yukleyen', 'description': 'Yukleyen'},
                    {'name': 'guncelleme_tarihi', 'description': 'Guncelleme Tarihi'},
                    {'name': 'guncelleyen', 'description': 'Guncelleyen'},
                    {'name': 'kaynak_tablo', 'description': 'Kaynak Tablo'},
                ],
            },
        }

        gen = MappingGenerator(config, catalog)
        entity_rows = gen.generate_entity_rows()
        attr_rows = gen.generate_attribute_rows()

        assert len(entity_rows) == len(catalog['tables'])
        assert len(attr_rows) > len(entity_rows)

        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
            path = f.name
        try:
            ExcelWriter.write(path, entity_rows, attr_rows)
            wb = load_workbook(path)
            assert wb.sheetnames == ['Source-DWH', 'Attribute_Level_Mapping']
            ws1 = wb['Source-DWH']
            ws2 = wb['Attribute_Level_Mapping']
            assert ws1.max_row == len(entity_rows) + 1
            assert ws2.max_row == len(attr_rows) + 1
            wb.close()
        finally:
            os.unlink(path)
