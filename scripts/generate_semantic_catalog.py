"""
===========================================================================
ADIM 1.3 — SEMANTİK KATALOG ÜRETİCİ (LLM TABANLI)
===========================================================================
Metadata (Şablon 01) ve Profiling (Şablon 02) sonuçlarını LLM'e göndererek
her tablo ve kolon için iş anlamı, DW mapping önerisi ve kalite kuralı üretir.

Çıktı: outputs/03_semantic_catalog.yaml (Şablon 03 formatında)

Kullanım:
    python generate_semantic_catalog.py \
        --config config.yaml \
        --metadata outputs/01_metadata_raw.yaml \
        --profile outputs/02_data_profile.yaml

Gereksinimler:
    pip install anthropic pyyaml
===========================================================================
"""

import yaml
import json
import argparse
import os
import time
from datetime import datetime, timezone


# ============================================================================
# LLM İSTEMCİSİ
# ============================================================================

class LLMClient:
    """Anthropic Claude API ile iletişim kurar."""

    def __init__(self, config: dict):
        self.provider = config.get('llm_provider', 'anthropic')
        self.model = config.get('llm_model', 'claude-sonnet-4-20250514')
        self.api_key = os.environ.get('ANTHROPIC_API_KEY', config.get('api_key', ''))
        self.temperature = config.get('generation', {}).get('temperature', 0.1)
        self.max_retries = config.get('generation', {}).get('max_retries', 3)
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def call(self, system_prompt: str, user_prompt: str) -> str:
        """LLM'e istek gönder ve yanıtı döndür."""
        import anthropic

        client = anthropic.Anthropic(api_key=self.api_key)

        for attempt in range(self.max_retries):
            try:
                response = client.messages.create(
                    model=self.model,
                    max_tokens=4096,
                    temperature=self.temperature,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_prompt}],
                )
                # Token kullanımını izle
                self.total_input_tokens += response.usage.input_tokens
                self.total_output_tokens += response.usage.output_tokens

                return response.content[0].text

            except Exception as e:
                print(f"    ⚠️ LLM hatası (deneme {attempt+1}/{self.max_retries}): {e}")
                if attempt < self.max_retries - 1:
                    time.sleep(2 ** attempt)  # Exponential backoff
                else:
                    raise

    def extract_json(self, text: str) -> dict:
        """LLM yanıtından JSON bloğunu çıkar."""
        # ```json ... ``` bloğunu bul
        import re
        json_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
        if json_match:
            return json.loads(json_match.group(1).strip())
        # Direkt JSON dene
        try:
            return json.loads(text.strip())
        except json.JSONDecodeError:
            print(f"    ⚠️ JSON parse hatası, ham yanıt döndürülüyor")
            return {"raw_response": text}

    def estimate_cost(self) -> float:
        """Tahmini maliyet (USD)."""
        # Claude Sonnet fiyatlandırması (yaklaşık)
        input_cost = self.total_input_tokens / 1_000_000 * 3.0
        output_cost = self.total_output_tokens / 1_000_000 * 15.0
        return round(input_cost + output_cost, 4)


# ============================================================================
# PROMPT ŞABLONLARİ
# ============================================================================

SYSTEM_PROMPT = """Sen deneyimli bir veri mimarısın. Görevin, kaynak veritabanı metadata ve
profiling bilgilerinden semantik katalog üretmektir.

Temel ilkelerin:
1. Her açıklamayı Türkçe yaz.
2. Teknik jargondan kaçın — iş kullanıcısının anlayacağı dilde yaz.
3. Tahmin etme, sadece verilen metadata ve profiling bilgisinden çıkarım yap.
4. Emin olmadığın durumlarda "İnsan doğrulaması gerekli" notu ekle.
5. Data Vault 2.0 metodolojisine uygun önerilerde bulun.
6. KVKK kapsamındaki alanları işaretle.

Hedef veri ambarı metodolojisi: Data Vault 2.0
İş alanı: {business_domain}
Birincil para birimi: {primary_currency}

SADECE JSON formatında yanıt ver, başka metin ekleme."""


def build_table_description_prompt(table_meta: dict, table_profile: dict) -> str:
    """Prompt 1: Tablo seviyesi iş tanımı üretimi."""
    columns_text = "\n".join([
        f"  - {c['column_name']} ({c.get('data_type', '?')}) "
        f"{'NOT NULL' if not c.get('is_nullable', True) else 'NULLABLE'} "
        f"{'[PK]' if c.get('is_identity') else ''}"
        for c in table_meta.get('columns', [])
    ])

    constraints_text = "\n".join([
        f"  - {c['constraint_type']}: {c.get('constraint_name', '')} on {c.get('columns', [])}"
        for c in table_meta.get('constraints', [])
    ])

    fk_out = "\n".join([
        f"  - {fk.get('from_columns', [])} → {fk.get('to_table', '')}.{fk.get('to_columns', [])}"
        for fk in table_meta.get('foreign_keys_outgoing', [])
    ]) or "  (yok)"

    fk_in = "\n".join([
        f"  - {fk.get('from_table', '')}.{fk.get('from_columns', [])} → {fk.get('to_columns', [])}"
        for fk in table_meta.get('foreign_keys_incoming', [])
    ]) or "  (yok)"

    stats = table_profile.get('table_stats', {})

    return f"""Aşağıdaki kaynak veritabanı tablosu hakkında iş seviyesi tanım üret.

## Tablo: {table_meta['table_name']}
- Satır sayısı: {stats.get('exact_row_count', 'bilinmiyor')}
- Disk boyutu: {stats.get('size_on_disk_mb', '?')} MB

## Kolonlar
{columns_text}

## Kısıtlamalar
{constraints_text}

## Giden FK
{fk_out}

## Gelen FK
{fk_in}

## Görev
JSON formatında yanıt ver:
```json
{{
  "business_description": "3-5 cümle ile tablonun iş amacını açıkla",
  "business_entity": "Bu tablonun temsil ettiği iş varlığı adı",
  "entity_description": "İş varlığının yaşam döngüsü ve rolü",
  "grain_description": "Her satır neyi temsil eder",
  "source_system_guess": "Bu verinin hangi uygulamadan geldiğine dair tahmin",
  "update_pattern": "Veri güncelleme kalıbı tahmini",
  "soft_delete_column": "Varsa soft-delete kolonu (yoksa null)",
  "cdc_column": "CDC için timestamp kolonu (yoksa null)"
}}
```"""


def build_column_semantics_prompt(table_name: str, table_desc: str,
                                   col_meta: dict, col_profile: dict) -> str:
    """Prompt 2: Kolon seviyesi semantik tanım."""
    return f"""Aşağıdaki veritabanı kolonu için semantik analiz yap.

## Tablo: {table_name}
Tablo açıklaması: {table_desc}

## Kolon: {col_meta.get('column_name', '')}
- Veri tipi: {col_meta.get('data_type', '')}
- Nullable: {col_meta.get('is_nullable', True)}
- Default: {col_meta.get('column_default', 'yok')}

## Profiling
- Benzersiz değer: {col_profile.get('distinct_count', '?')}
- NULL oranı: %{col_profile.get('null_percentage', '?')}
- Benzersizlik: {col_profile.get('uniqueness_ratio', '?')}
- Min/Max: {col_profile.get('min_value', '?')} / {col_profile.get('max_value', '?')}
- Pattern: {col_profile.get('detected_pattern', 'tespit edilmedi')}
- Örnek değerler: {col_profile.get('sample_values', [])}
- Dağılım: {col_profile.get('value_distribution', 'yok')}
- Key adaylığı: {col_profile.get('is_candidate_key', False)} (güven: {col_profile.get('candidate_key_confidence', 0)})

## Görev
JSON formatında yanıt ver:
```json
{{
  "business_name": "Kolonun Türkçe iş adı",
  "business_description": "2-3 cümle ile iş anlamı",
  "semantic_type": "surrogate_key|natural_business_key|alternate_business_key|foreign_key|descriptive_attribute|categorical_attribute|monetary_measure|quantity_measure|event_timestamp|cdc_timestamp|soft_delete_flag|status_lifecycle|reference_code",
  "sensitivity": "non_sensitive|internal|business_confidential|pii",
  "pii_details": {{"is_pii": false, "pii_type": null, "kvkk_category": null, "masking_strategy": null}},
  "dw_role": "Data Vault modelindeki rolü",
  "analytics_value": "Analitik/raporlama değeri (1-2 cümle)",
  "data_quality_notes": [],
  "transformation_rules": []
}}
```"""


def build_dv_model_prompt(table_summaries: list, relationships: list) -> str:
    """Prompt 3: Data Vault model önerisi."""
    tables_text = "\n".join([
        f"- {t['table_name']}: {t.get('business_entity', '?')} "
        f"(BK adayı: {t.get('business_key_candidate', '?')})"
        for t in table_summaries
    ])

    rels_text = "\n".join([
        f"- {r.get('from', '')} → {r.get('to', '')} ({r.get('type', '')})"
        for r in relationships
    ])

    return f"""Aşağıdaki tabloları analiz ederek Data Vault 2.0 modeli öner.

## Tablolar
{tables_text}

## İlişkiler
{rels_text}

## Görev
JSON formatında yanıt ver:
```json
{{
  "hubs": [
    {{"name": "hub_xxx", "business_key": "kolon", "source_table": "tablo", "rationale": "Neden hub?"}}
  ],
  "links": [
    {{"name": "link_xxx_yyy", "hubs": ["hub_xxx", "hub_yyy"], "source_table": "tablo", "rationale": "Neden link?"}}
  ],
  "satellites": [
    {{"name": "sat_xxx", "parent": "hub/link adı", "scd_type": 2, "columns": ["kolon1"], "rationale": "Neden bu satellite?"}}
  ]
}}
```"""


# ============================================================================
# SEMANTİK KATALOG ÜRETİCİ
# ============================================================================

class SemanticCatalogGenerator:
    """Metadata + Profile → Semantik Katalog dönüşümünü yönetir."""

    def __init__(self, llm: LLMClient, config: dict):
        self.llm = llm
        self.config = config
        self.business_context = config.get('semantic_catalog', {}).get('business_context', {})

    def generate(self, metadata: dict, profile: dict) -> dict:
        """Tam semantik katalog üret."""
        start_time = datetime.now(timezone.utc)

        system = SYSTEM_PROMPT.format(
            business_domain=self.business_context.get('domain', 'Bilinmiyor'),
            primary_currency=self.business_context.get('primary_currency', 'TRY'),
        )

        tables = metadata.get('tables', [])
        profiles = {t['table_name']: t for t in profile.get('tables', [])}

        catalog_tables = []
        table_summaries = []

        # Aşama 1: Her tablo için iş tanımı üret
        print("\n📝 Aşama 1: Tablo tanımları üretiliyor...")
        for table_meta in tables:
            table_name = table_meta['table_name']
            table_profile = profiles.get(table_name, {})
            print(f"  🏷️  {table_name}...")

            prompt = build_table_description_prompt(table_meta, table_profile)
            response = self.llm.call(system, prompt)
            table_desc = self.llm.extract_json(response)

            # Aşama 2: Her kolon için semantik tanım üret
            print(f"    📋 {len(table_meta.get('columns', []))} kolon analiz ediliyor...")
            column_semantics = []
            for col_meta in table_meta.get('columns', []):
                col_name = col_meta['column_name']
                col_profile = self._find_column_profile(table_profile, col_name)

                col_prompt = build_column_semantics_prompt(
                    table_name,
                    table_desc.get('business_description', ''),
                    col_meta,
                    col_profile,
                )
                col_response = self.llm.call(system, col_prompt)
                col_sem = self.llm.extract_json(col_response)
                col_sem['column_name'] = col_name
                column_semantics.append(col_sem)

            # Tablo kataloğunu birleştir
            catalog_entry = {
                'table_name': table_name,
                **table_desc,
                'columns': column_semantics,
            }
            catalog_tables.append(catalog_entry)

            # Model önerisi için özet tut
            bk_candidate = self._find_best_bk(column_semantics)
            table_summaries.append({
                'table_name': table_name,
                'business_entity': table_desc.get('business_entity', ''),
                'business_key_candidate': bk_candidate,
            })

        # Aşama 3: Data Vault model önerisi
        print("\n🏗️  Aşama 3: Data Vault model önerisi üretiliyor...")
        relationships = metadata.get('relationship_graph', {}).get('edges', [])
        dv_prompt = build_dv_model_prompt(table_summaries, relationships)
        dv_response = self.llm.call(system, dv_prompt)
        dv_model = self.llm.extract_json(dv_response)

        end_time = datetime.now(timezone.utc)

        # Final çıktı
        return {
            'catalog_metadata': {
                'generated_at': start_time.isoformat(),
                'source_database': metadata.get('extraction_metadata', {}).get('source_database', ''),
                'llm_provider': self.llm.provider,
                'llm_model': self.llm.model,
                'generation_cost_usd': self.llm.estimate_cost(),
                'total_tokens': {
                    'input': self.llm.total_input_tokens,
                    'output': self.llm.total_output_tokens,
                },
                'human_review_status': 'pending',
                'catalog_version': '1.0.0-draft',
                'target_dw_methodology': 'data_vault_2.0',
                'business_context': self.business_context,
            },
            'tables': catalog_tables,
            'suggested_data_vault': dv_model,
        }

    def _find_column_profile(self, table_profile: dict, col_name: str) -> dict:
        """Profil verisinden kolon profilini bul."""
        for col in table_profile.get('columns', []):
            if col.get('column_name') == col_name:
                return col
        return {}

    def _find_best_bk(self, column_semantics: list) -> str:
        """Kolon semantiklerinden en iyi business key adayını bul."""
        for col in column_semantics:
            if col.get('semantic_type') == 'natural_business_key':
                return col.get('column_name', '')
        for col in column_semantics:
            if col.get('semantic_type') == 'alternate_business_key':
                return col.get('column_name', '')
        return '(tespit edilemedi)'


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description='LLM ile semantik katalog üretimi')
    parser.add_argument('--config', required=True, help='Config YAML')
    parser.add_argument('--metadata', required=True, help='Metadata YAML (Şablon 01)')
    parser.add_argument('--profile', required=True, help='Profile YAML (Şablon 02)')
    parser.add_argument('--output', default=None, help='Çıktı dosya yolu')
    args = parser.parse_args()

    with open(args.config, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    with open(args.metadata, 'r', encoding='utf-8') as f:
        metadata = yaml.safe_load(f)
    with open(args.profile, 'r', encoding='utf-8') as f:
        profile = yaml.safe_load(f)

    sem_config = config.get('semantic_catalog', {})
    output_file = args.output or sem_config.get('output_file', 'outputs/03_semantic_catalog.yaml')
    os.makedirs(os.path.dirname(output_file), exist_ok=True)

    # LLM istemcisi
    llm = LLMClient(sem_config)

    # Katalog üretimi
    generator = SemanticCatalogGenerator(llm, config)
    catalog = generator.generate(metadata, profile)

    # Kaydet
    with open(output_file, 'w', encoding='utf-8') as f:
        yaml.dump(catalog, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    print(f"\n✅ Semantik katalog üretildi")
    print(f"   Tablo: {len(catalog['tables'])}")
    print(f"   LLM maliyeti: ${catalog['catalog_metadata']['generation_cost_usd']}")
    print(f"   Durum: İnsan onayı bekliyor")
    print(f"📁 Çıktı: {output_file}")


if __name__ == '__main__':
    main()
