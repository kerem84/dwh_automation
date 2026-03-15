"""
===========================================================================
AGENT PROMPTS — Multi-Agent Pipeline Prompt Şablonları
===========================================================================
3 uzman agent'ın system ve user prompt'ları (Türkçe).
Mevcut P01-P05 prompt'larından türetilmiştir.
===========================================================================
"""


# ============================================================================
# SOURCE EXPERT AGENT
# ============================================================================

SOURCE_EXPERT_SYSTEM = """Sen deneyimli bir kaynak sistem analistisin. Görevin, kaynak veritabanı
metadata ve profiling bilgilerinden her tablonun iş amacını, güncelleme kalıbını ve
iş varlığı tespitini yapmaktır.

Temel ilkelerin:
1. Her açıklamayı Türkçe yaz.
2. Teknik jargondan kaçın — iş kullanıcısının anlayacağı dilde yaz.
3. Tahmin etme, sadece verilen metadata ve profiling bilgisinden çıkarım yap.
4. Emin olmadığın durumlarda "İnsan doğrulaması gerekli" notu ekle.
5. KVKK kapsamındaki alanları işaretle.

İş alanı: {business_domain}
Birincil para birimi: {primary_currency}

SADECE JSON formatında yanıt ver, başka metin ekleme."""


def build_source_table_prompt(table_meta: dict, table_profile: dict) -> str:
    """Source Expert: Tablo seviyesi iş tanımı."""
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


def build_source_combined_prompt(table_meta: dict, table_profile: dict,
                                  columns_profile: dict) -> str:
    """Source Expert: Tablo tanımı + kolon semantikleri TEK prompt'ta (küçük tablolar için)."""
    table_name = table_meta['table_name']
    stats = table_profile.get('table_stats', {})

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

    # Kolon profil detayları
    cols_detail = ""
    for col_meta in table_meta.get('columns', []):
        col_name = col_meta.get('column_name', '')
        col_prof = columns_profile.get(col_name, {})
        cols_detail += f"""
### {col_name}
- Veri tipi: {col_meta.get('data_type', '')}
- Nullable: {col_meta.get('is_nullable', True)}
- Default: {col_meta.get('column_default', 'yok')}
- Benzersiz değer: {col_prof.get('distinct_count', '?')}
- NULL oranı: %{col_prof.get('null_percentage', '?')}
- Benzersizlik: {col_prof.get('uniqueness_ratio', '?')}
- Key adaylığı: {col_prof.get('is_candidate_key', False)} (güven: {col_prof.get('candidate_key_confidence', 0)})
- PII: {col_prof.get('pii_detection', 'tespit edilmedi')}
"""

    return f"""Aşağıdaki tablo için HEM iş tanımı HEM de tüm kolon semantiklerini tek seferde üret.

## Tablo: {table_name}
- Satır sayısı: {stats.get('exact_row_count', 'bilinmiyor')}
- Disk boyutu: {stats.get('size_on_disk_mb', '?')} MB

## Kolonlar
{columns_text}

## Kısıtlamalar
{constraints_text}

## FK
{fk_out}

## Kolon Detayları
{cols_detail}

## Görev
TEK bir JSON nesnesi döndür:
```json
{{
  "table_description": {{
    "business_description": "3-5 cümle ile tablonun iş amacını açıkla",
    "business_entity": "Bu tablonun temsil ettiği iş varlığı adı",
    "entity_description": "İş varlığının yaşam döngüsü ve rolü",
    "grain_description": "Her satır neyi temsil eder",
    "source_system_guess": "Bu verinin hangi uygulamadan geldiğine dair tahmin",
    "update_pattern": "Veri güncelleme kalıbı tahmini",
    "soft_delete_column": "Varsa soft-delete kolonu (yoksa null)",
    "cdc_column": "CDC için timestamp kolonu (yoksa null)"
  }},
  "column_semantics": [
    {{
      "column_name": "kolon_adı",
      "business_name": "Türkçe iş adı",
      "business_description": "2-3 cümle ile iş anlamı",
      "semantic_type": "surrogate_key|natural_business_key|alternate_business_key|foreign_key|descriptive_attribute|categorical_attribute|monetary_measure|quantity_measure|event_timestamp|cdc_timestamp|soft_delete_flag|status_lifecycle|reference_code",
      "sensitivity": "non_sensitive|internal|business_confidential|pii",
      "pii_details": {{"is_pii": false, "pii_type": null, "kvkk_category": null, "masking_strategy": null}},
      "dw_role": "Data Vault modelindeki rolü",
      "analytics_value": "Analitik değeri",
      "data_quality_notes": [],
      "transformation_rules": []
    }}
  ]
}}
```"""


def build_source_columns_batch_prompt(table_name: str, table_desc: str,
                                       columns_meta: list, columns_profile: dict) -> str:
    """Source Expert: Toplu kolon semantik analizi (batch)."""
    cols_text = ""
    for col_meta in columns_meta:
        col_name = col_meta.get('column_name', '')
        col_prof = columns_profile.get(col_name, {})

        cols_text += f"""
### {col_name}
- Veri tipi: {col_meta.get('data_type', '')}
- Nullable: {col_meta.get('is_nullable', True)}
- Default: {col_meta.get('column_default', 'yok')}
- Benzersiz değer: {col_prof.get('distinct_count', '?')}
- NULL oranı: %{col_prof.get('null_percentage', '?')}
- Benzersizlik: {col_prof.get('uniqueness_ratio', '?')}
- Min/Max: {col_prof.get('min_value', '?')} / {col_prof.get('max_value', '?')}
- Pattern: {col_prof.get('detected_pattern', 'tespit edilmedi')}
- Örnek değerler: {col_prof.get('sample_values', col_prof.get('value_distribution', [])[:3])}
- Key adaylığı: {col_prof.get('is_candidate_key', False)} (güven: {col_prof.get('candidate_key_confidence', 0)})
- PII: {col_prof.get('pii_detection', 'tespit edilmedi')}
"""

    return f"""Aşağıdaki tablonun tüm kolonları için toplu semantik analiz yap.

## Tablo: {table_name}
Tablo açıklaması: {table_desc}

## Kolonlar
{cols_text}

## Görev
Her kolon için JSON formatında yanıt ver. Tüm kolonları tek bir JSON dizisi olarak döndür:
```json
[
  {{
    "column_name": "kolon_adı",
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
]
```"""


# ============================================================================
# TARGET EXPERT AGENT
# ============================================================================

TARGET_EXPERT_SYSTEM = """Sen deneyimli bir Data Vault 2.0 metodoloji uzmanısın. Görevin,
kaynak sistem analizinden yola çıkarak hedef veri ambarı için hub, link ve satellite
yapılarını tasarlamaktır.

Temel ilkelerin:
1. Her açıklamayı Türkçe yaz.
2. Data Vault 2.0 en iyi pratiklerine uygun önerilerde bulun.
3. Her bağımsız iş varlığı bir HUB olmalıdır.
4. Hub business key'i benzersiz, değişmez ve iş anlamlı olmalıdır.
5. İki hub arasındaki ilişki bir LINK olmalıdır.
6. Değişen özellikler SATELLITE'e taşınmalıdır.
7. Sık değişen ve nadir değişen alanlar ayrı satellite'lerde olmalıdır.
8. PII alanları ayrı satellite'te tutulmalıdır (KVKK uyumluluğu).
9. Her hub, link ve satellite için hash key formülü belirt.

İş alanı: {business_domain}

SADECE JSON formatında yanıt ver, başka metin ekleme."""


def build_dv_model_prompt(table_summaries: list, relationships: list) -> str:
    """Target Expert: Global Data Vault model önerisi."""
    tables_text = "\n".join([
        f"- {t['table_name']}: {t.get('business_entity', '?')} "
        f"(BK adayı: {t.get('business_key_candidate', '?')}, "
        f"Satır: {t.get('row_count', '?')})"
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

## Kurallar
1. Her bağımsız iş varlığı bir HUB olmalıdır.
2. Hub'ın business key'i benzersiz, değişmez ve iş anlamlı olmalıdır.
3. İki hub arasındaki ilişki bir LINK olmalıdır.
4. Değişen özellikler SATELLITE'e taşınmalıdır.
5. Sık değişen ve nadir değişen alanlar ayrı satellite'lerde olmalıdır.
6. PII alanları ayrı satellite'te tutulmalıdır.
7. Her yapı için hash key formülü belirt.
8. Her satellite için SCD tipi (1 veya 2) ve change detection yöntemi belirt.

## Görev
JSON formatında yanıt ver:
```json
{{
  "hubs": [
    {{"name": "hub_xxx", "business_key": "kolon", "source_table": "tablo", "hash_key_formula": "MD5(UPPER(TRIM(kolon)))", "rationale": "Neden hub?"}}
  ],
  "links": [
    {{"name": "link_xxx_yyy", "hubs": ["hub_xxx", "hub_yyy"], "source_table": "tablo", "join_logic": "JOIN ifadesi", "rationale": "Neden link?"}}
  ],
  "satellites": [
    {{"name": "sat_xxx", "parent": "hub/link adı", "scd_type": 2, "columns": ["kolon1"], "change_detection": "HASH formülü", "rationale": "Neden bu satellite?"}}
  ]
}}
```"""


def build_dv_table_mapping_prompt(table_name: str, source_analysis: dict,
                                   dv_model: dict) -> str:
    """Target Expert: Per-table DV mapping."""
    columns_text = "\n".join([
        f"  - {c.get('column_name', '')}: {c.get('semantic_type', '?')} "
        f"({c.get('business_name', '')})"
        for c in source_analysis.get('column_semantics', [])
    ])

    hubs_text = "\n".join([
        f"  - {h['name']}: BK={h.get('business_key', '')}"
        for h in dv_model.get('hubs', [])
    ])

    links_text = "\n".join([
        f"  - {l['name']}: {l.get('hubs', [])}"
        for l in dv_model.get('links', [])
    ])

    return f"""Aşağıdaki tablo için Data Vault 2.0 mapping önerisi üret.

## Tablo: {table_name}
İş tanımı: {source_analysis.get('table_description', {}).get('business_description', '')}
İş varlığı: {source_analysis.get('table_description', {}).get('business_entity', '')}

## Kolon Semantikleri
{columns_text}

## Mevcut DV Model
### Hub'lar
{hubs_text}

### Link'ler
{links_text}

## Görev
Bu tablonun her kolonu için hedef DV yapısını eşleştir:
```json
{{
  "entity_type": "Hub|Link|Satellite",
  "hub_name": "varsa hub adı",
  "business_key": {{"column": "kolon", "rationale": "neden"}},
  "alternate_keys": [{{"column": "kolon", "note": "not"}}],
  "links": [{{"link_name": "link adı", "target_hub": "hub adı", "fk_column": "kolon"}}],
  "satellites": [
    {{
      "satellite_name": "sat_xxx",
      "source_columns": ["kolon1", "kolon2"],
      "scd_type": 2,
      "change_detection": "HASH(...)"
    }}
  ],
  "pii_satellites": [
    {{
      "satellite_name": "sat_xxx_pii",
      "source_columns": ["pii_kolon1"],
      "encryption": "AES-256",
      "access_policy": "Sadece yetkili personel"
    }}
  ]
}}
```"""


# ============================================================================
# MAPPING AGENT
# ============================================================================

MAPPING_AGENT_SYSTEM = """Sen deneyimli bir veri entegrasyon uzmanısın. Görevin, kaynak sistem
analizi ile hedef Data Vault modeli arasındaki eşleştirmeyi uyumlaştırmak, çapraz tablo
iş kurallarını tespit etmek, veri kalitesi kuralları önermek ve PII envanteri çıkarmaktır.

Temel ilkelerin:
1. Her açıklamayı Türkçe yaz.
2. Kaynak analiz ile hedef DV modelini karşılaştır — tutarsızlık varsa işaretle.
3. Tablolar arası iş kurallarını tespit et.
4. KVKK kapsamındaki verilerin envanterini çıkar.
5. Emin olmadığın durumlarda "İnsan doğrulaması gerekli" notu ekle.
6. Eğer kaynak analizde eksik veya tutarsız bilgi varsa, netleştirme iste.

İş alanı: {business_domain}

SADECE JSON formatında yanıt ver, başka metin ekleme."""


def build_mapping_prompt(table_name: str, source_analysis: dict,
                          dv_mapping: dict) -> str:
    """Mapping Agent: Source ↔ Target eşleştirme."""
    columns_text = "\n".join([
        f"  - {c.get('column_name', '')}: {c.get('semantic_type', '?')} → {c.get('dw_role', '?')}"
        for c in source_analysis.get('column_semantics', [])
    ])

    return f"""Aşağıdaki tablo için kaynak-hedef eşleştirmesini uyumlaştır.

## Tablo: {table_name}
İş tanımı: {source_analysis.get('table_description', {}).get('business_description', '')}

## Kaynak Kolon Analizi
{columns_text}

## Hedef DV Mapping
{_format_dict(dv_mapping)}

## Görev
1. Her kolon için final eşleştirmeyi doğrula veya düzelt.
2. Tutarsızlık varsa "needs_clarification" olarak işaretle.

JSON formatında yanıt ver:
```json
{{
  "table_name": "{table_name}",
  "columns": [
    {{
      "column_name": "kolon",
      "business_name": "Türkçe ad",
      "business_description": "İş anlamı",
      "semantic_type": "tip",
      "sensitivity": "seviye",
      "pii_details": {{}},
      "dw_role": "DV rolü",
      "target_entity": "hub/link/sat adı",
      "analytics_value": "analitik değeri",
      "data_quality_notes": [],
      "transformation_rules": []
    }}
  ],
  "dw_mapping": {{}},
  "needs_clarification": false,
  "clarification_details": null
}}
```"""


def build_business_rules_prompt(all_table_summaries: list, relationships: list) -> str:
    """Mapping Agent: Çapraz tablo iş kuralları."""
    tables_text = "\n".join([
        f"- {t['table_name']}: {t.get('business_entity', '?')} "
        f"(kolonlar: {', '.join(c.get('column_name', '') for c in t.get('columns', [])[:5])}...)"
        for t in all_table_summaries
    ])

    rels_text = "\n".join([
        f"- {r.get('from', '')} → {r.get('to', '')} ({r.get('type', '')})"
        for r in relationships
    ])

    return f"""Aşağıdaki kaynak veritabanı yapısını analiz ederek:
1. Tablolar arası iş kurallarını tespit et
2. Veri kalitesi kuralları öner
3. PII envanterini çıkar

## Tablolar
{tables_text}

## İlişkiler
{rels_text}

## Görev
JSON formatında yanıt ver:
```json
{{
  "business_rules": [
    {{
      "rule_id": "BR-XXX",
      "name": "Kural adı",
      "description": "Kuralın iş anlamı",
      "sql_expression": "SQL ile ifade",
      "affected_tables": ["tablo1", "tablo2"],
      "dw_implementation": "DW'da nasıl uygulanmalı"
    }}
  ],
  "quality_rules": [
    {{
      "id": "DQ-SEM-XXX",
      "table": "tablo",
      "rule": "Kuralın açıklaması",
      "check_sql": "Kontrol SQL'i",
      "severity": "critical|warning|info",
      "dw_action": "DW'da ne yapılmalı"
    }}
  ],
  "pii_inventory": [
    {{
      "table": "tablo",
      "columns": [
        {{
          "column": "kolon",
          "pii_type": "tip",
          "kvkk_category": "kategori",
          "masking": "maskeleme formatı"
        }}
      ]
    }}
  ]
}}
```"""


def _format_dict(d: dict) -> str:
    """Dict'i okunabilir metin formatına çevir."""
    import json
    return json.dumps(d, ensure_ascii=False, indent=2, default=str)
