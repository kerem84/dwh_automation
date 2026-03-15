"""
===========================================================================
ADIM 1.3A — SEMANTİK KATALOG ÜRETİCİ (MULTI-AGENT LangGraph PIPELINE)
===========================================================================
3 uzman agent (Source Expert, Target Expert, Mapping Agent) işbirliği ile
metadata + profile → semantik katalog + DV2.0 mapping üretir.

Özellikler:
  - Paralel LLM çağrıları (asyncio + semaphore ile rate limiting)
  - SQLite checkpointing (kaldığı yerden devam)
  - Feedback loop (max 2 iterasyon)

Çıktı: outputs/03_semantic_catalog.yaml (Şablon 03 formatında)

Kullanım:
    python generate_semantic_catalog_agents.py \
        --config config.yaml \
        --metadata outputs/01_metadata_raw.yaml \
        --profile outputs/02_data_profile.yaml

    # Kaldığı yerden devam:
    python generate_semantic_catalog_agents.py \
        --config config.yaml \
        --metadata outputs/01_metadata_raw.yaml \
        --profile outputs/02_data_profile.yaml \
        --resume

Gereksinimler:
    pip install langgraph langchain-openai langchain-core python-dotenv \
               pyyaml langgraph-checkpoint-sqlite aiosqlite
===========================================================================
"""

import yaml
import json
import re
import argparse
import asyncio
import os
import time
from datetime import datetime, timezone

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from langgraph.graph import StateGraph, START, END

from agent_state import PipelineState
from agent_prompts import (
    SOURCE_EXPERT_SYSTEM,
    build_source_table_prompt,
    build_source_columns_batch_prompt,
    build_source_combined_prompt,
    TARGET_EXPERT_SYSTEM,
    build_dv_model_prompt,
    build_dv_table_mapping_prompt,
    MAPPING_AGENT_SYSTEM,
    build_mapping_prompt,
    build_business_rules_prompt,
)


# ============================================================================
# LLM YARDIMCILAR
# ============================================================================

def get_llm(config: dict) -> ChatOpenAI:
    """Config'den LLM client oluştur (OpenRouter üzerinden)."""
    agent_cfg = config.get('agent_pipeline', {})
    llm_cfg = agent_cfg.get('llm', {})

    api_key = os.getenv('OPENROUTER_API_KEY', '')
    base_url = llm_cfg.get('base_url', 'https://openrouter.ai/api/v1')
    model = llm_cfg.get('model', 'minimax/minimax-m2.5')
    temperature = llm_cfg.get('temperature', 0.0)
    max_retries = llm_cfg.get('max_retries', 3)

    return ChatOpenAI(
        model=model,
        openai_api_key=api_key,
        openai_api_base=base_url,
        temperature=temperature,
        max_retries=max_retries,
        timeout=300.0,
    )


async def allm_call(llm: ChatOpenAI, system_prompt: str, user_prompt: str,
                     max_retries: int = 3) -> tuple[str, int, int]:
    """Async LLM çağrısı. (content, input_tokens, output_tokens) döndürür."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]

    for attempt in range(max_retries):
        try:
            response = await llm.ainvoke(messages)
            usage = getattr(response, 'usage_metadata', None) or {}
            in_tok = usage.get('input_tokens', 0) if isinstance(usage, dict) else 0
            out_tok = usage.get('output_tokens', 0) if isinstance(usage, dict) else 0
            return response.content, in_tok, out_tok
        except Exception as e:
            print(f"    ⚠️ LLM hatası (deneme {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                await asyncio.sleep(2 ** attempt)
            else:
                raise


def extract_json(text: str) -> dict | list:
    """LLM yanıtından JSON bloğunu çıkar."""
    json_match = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
    if json_match:
        try:
            return json.loads(json_match.group(1).strip())
        except json.JSONDecodeError:
            pass
    try:
        return json.loads(text.strip())
    except json.JSONDecodeError:
        print(f"    ⚠️ JSON parse hatası, ham yanıt döndürülüyor")
        return {"raw_response": text}


def _get_max_concurrent(config: dict) -> int:
    """Config'den max paralel çağrı sayısını al."""
    return config.get('agent_pipeline', {}).get('max_concurrent', 5)


# ============================================================================
# GRAPH NODE'LARI
# ============================================================================

def load_inputs(state: PipelineState) -> dict:
    """YAML girdilerini yükle, tablo listesini hazırla."""
    updates = {}
    if state.get('config_path') and not state.get('config'):
        with open(state['config_path'], 'r', encoding='utf-8') as f:
            updates['config'] = yaml.safe_load(f)
    if state.get('metadata_path') and not state.get('metadata'):
        with open(state['metadata_path'], 'r', encoding='utf-8') as f:
            updates['metadata'] = yaml.safe_load(f)
    if state.get('profile_path') and not state.get('profile'):
        with open(state['profile_path'], 'r', encoding='utf-8') as f:
            updates['profile'] = yaml.safe_load(f)

    metadata = updates.get('metadata', state.get('metadata', {}))
    tables = [t['table_name'] for t in metadata.get('tables', [])]

    print(f"\n📂 Girdiler yüklendi: {len(tables)} tablo bulundu")
    print(f"   Tablolar: {', '.join(tables)}")

    return {
        **updates,
        'tables_to_process': tables,
        'tables_to_reanalyze': [],
        'source_analyses': {},
        'dv_model': {},
        'table_dv_mappings': {},
        'mapping_results': [],
        'business_rules': [],
        'quality_rules': [],
        'pii_inventory': [],
        'needs_clarification': False,
        'clarification_request': '',
        'iteration_count': 0,
        'total_input_tokens': 0,
        'total_output_tokens': 0,
    }


# --------------------------------------------------------------------------
# SOURCE EXPERT — Paralel tablo analizi
# --------------------------------------------------------------------------

def _get_small_table_threshold(config: dict) -> int:
    """Küçük tablo eşiği: bu kadar veya daha az kolonu olan tablolar tek çağrıda işlenir."""
    return config.get('agent_pipeline', {}).get('small_table_threshold', 10)


async def _source_expert_parallel(config: dict, metadata: dict, profile: dict,
                                   only_tables: list[str] | None = None) -> tuple[dict, int, int]:
    """Tabloları paralel olarak analiz et. only_tables verilirse sadece onları işler."""
    llm = get_llm(config)
    sem = asyncio.Semaphore(_get_max_concurrent(config))

    agent_cfg = config.get('agent_pipeline', {}).get('agents', {}).get('source_expert', {})
    max_cols_per_batch = agent_cfg.get('max_columns_per_batch', 20)
    small_threshold = _get_small_table_threshold(config)

    business_ctx = config.get('semantic_catalog', {}).get('business_context', {})
    system = SOURCE_EXPERT_SYSTEM.format(
        business_domain=business_ctx.get('domain', 'Bilinmiyor'),
        primary_currency=business_ctx.get('primary_currency', 'TRY'),
    )

    all_tables = metadata.get('tables', [])
    # Seçici feedback: sadece belirtilen tabloları işle
    if only_tables:
        tables = [t for t in all_tables if t['table_name'] in only_tables]
    else:
        tables = all_tables

    profiles = {t['table_name']: t for t in profile.get('tables', [])}
    total_in, total_out = 0, 0
    total_count = len(all_tables)

    async def process_table_combined(idx: int, table_meta: dict) -> tuple[str, dict]:
        """Küçük tablo: tablo tanımı + kolon semantikleri TEK çağrıda."""
        nonlocal total_in, total_out
        table_name = table_meta['table_name']
        table_profile = profiles.get(table_name, {})
        col_profiles = {c.get('column_name'): c for c in table_profile.get('columns', [])}

        async with sem:
            print(f"  ⚡ [{idx + 1}/{total_count}] {table_name} — birleşik analiz ({len(table_meta.get('columns', []))} kolon)")
            prompt = build_source_combined_prompt(table_meta, table_profile, col_profiles)
            resp, i_t, o_t = await allm_call(llm, system, prompt)
            total_in += i_t; total_out += o_t
            result = extract_json(resp)

        table_desc = result.get('table_description', {}) if isinstance(result, dict) else {}
        col_semantics = result.get('column_semantics', []) if isinstance(result, dict) else []
        bk_candidate = _find_best_bk(col_semantics)

        return table_name, {
            'table_description': table_desc,
            'column_semantics': col_semantics,
            'business_key_candidate': bk_candidate,
        }

    async def process_table_standard(idx: int, table_meta: dict) -> tuple[str, dict]:
        """Büyük tablo: tablo tanımı + kolon batch'leri ayrı çağrılarda."""
        nonlocal total_in, total_out
        table_name = table_meta['table_name']
        table_profile = profiles.get(table_name, {})

        async with sem:
            print(f"  🔍 [{idx + 1}/{total_count}] {table_name} — tablo tanımı...")
            prompt = build_source_table_prompt(table_meta, table_profile)
            resp, i_t, o_t = await allm_call(llm, system, prompt)
            total_in += i_t; total_out += o_t
            table_desc = extract_json(resp)

        columns = table_meta.get('columns', [])
        col_profiles = {c.get('column_name'): c for c in table_profile.get('columns', [])}
        all_col_semantics = []

        for batch_start in range(0, len(columns), max_cols_per_batch):
            batch = columns[batch_start:batch_start + max_cols_per_batch]
            async with sem:
                print(f"  📋 [{idx + 1}/{total_count}] {table_name} — kolon batch ({batch_start + 1}-{min(batch_start + len(batch), len(columns))}/{len(columns)})")
                col_prompt = build_source_columns_batch_prompt(
                    table_name, table_desc.get('business_description', ''),
                    batch, col_profiles,
                )
                col_resp, i_t, o_t = await allm_call(llm, system, col_prompt)
                total_in += i_t; total_out += o_t
                col_semantics = extract_json(col_resp)

            if isinstance(col_semantics, list):
                all_col_semantics.extend(col_semantics)
            elif isinstance(col_semantics, dict) and 'raw_response' not in col_semantics:
                all_col_semantics.append(col_semantics)

        bk_candidate = _find_best_bk(all_col_semantics)
        return table_name, {
            'table_description': table_desc,
            'column_semantics': all_col_semantics,
            'business_key_candidate': bk_candidate,
        }

    # Tablo gruplama: küçük tablolar birleşik, büyük tablolar standart
    tasks = []
    small_count = 0
    for i, t in enumerate(tables):
        col_count = len(t.get('columns', []))
        if col_count <= small_threshold:
            tasks.append(process_table_combined(i, t))
            small_count += 1
        else:
            tasks.append(process_table_standard(i, t))

    if small_count > 0:
        print(f"   📦 {small_count} küçük tablo birleşik modda (≤{small_threshold} kolon), {len(tables) - small_count} standart")

    results = await asyncio.gather(*tasks)

    source_analyses = {name: data for name, data in results}
    return source_analyses, total_in, total_out


def source_expert_agent(state: PipelineState) -> dict:
    """Source Expert: Tabloları paralel analiz et (seçici feedback destekli)."""
    reanalyze = state.get('tables_to_reanalyze', [])
    if reanalyze:
        print(f"\n🔍 Source Expert: {len(reanalyze)} tablo yeniden analiz ediliyor (seçici feedback)...")
        print(f"   Tablolar: {', '.join(reanalyze)}")
    else:
        print(f"\n🔍 Source Expert: {len(state['tables_to_process'])} tablo paralel analiz ediliyor...")

    new_analyses, in_tok, out_tok = asyncio.run(
        _source_expert_parallel(
            state['config'], state['metadata'], state['profile'],
            only_tables=reanalyze if reanalyze else None,
        )
    )

    # Seçici feedback: mevcut analizlerle birleştir
    if reanalyze:
        merged = dict(state['source_analyses'])
        merged.update(new_analyses)
        source_analyses = merged
    else:
        source_analyses = new_analyses

    return {
        'source_analyses': source_analyses,
        'tables_to_reanalyze': [],
        'total_input_tokens': state['total_input_tokens'] + in_tok,
        'total_output_tokens': state['total_output_tokens'] + out_tok,
    }


# --------------------------------------------------------------------------
# TARGET EXPERT — Paralel DV mapping
# --------------------------------------------------------------------------

async def _target_expert_parallel(config: dict, metadata: dict, profile: dict,
                                   source_analyses: dict) -> tuple[dict, dict, int, int]:
    """DV model + per-table mapping paralel üret."""
    llm = get_llm(config)
    sem = asyncio.Semaphore(_get_max_concurrent(config))

    business_ctx = config.get('semantic_catalog', {}).get('business_context', {})
    system = TARGET_EXPERT_SYSTEM.format(
        business_domain=business_ctx.get('domain', 'Bilinmiyor'),
    )

    total_in, total_out = 0, 0

    # 1) Global DV model (tek çağrı)
    table_summaries = []
    for tname, analysis in source_analyses.items():
        desc = analysis.get('table_description', {})
        table_prof = next(
            (t for t in profile.get('tables', []) if t['table_name'] == tname), {}
        )
        table_summaries.append({
            'table_name': tname,
            'business_entity': desc.get('business_entity', ''),
            'business_key_candidate': analysis.get('business_key_candidate', '?'),
            'row_count': table_prof.get('table_stats', {}).get('exact_row_count', '?'),
        })

    relationships = metadata.get('relationship_graph', {}).get('edges', [])

    print(f"  🏗️  Global DV model önerisi üretiliyor...")
    dv_prompt = build_dv_model_prompt(table_summaries, relationships)
    dv_resp, i_t, o_t = await allm_call(llm, system, dv_prompt)
    total_in += i_t; total_out += o_t
    dv_model = extract_json(dv_resp)

    # 2) Per-table DV mapping (paralel)
    print(f"  📐 Per-table DV mapping paralel üretiliyor ({len(source_analyses)} tablo)...")

    async def map_table(tname: str, analysis: dict) -> tuple[str, dict]:
        nonlocal total_in, total_out
        async with sem:
            print(f"    🔗 {tname}...")
            prompt = build_dv_table_mapping_prompt(tname, analysis, dv_model)
            resp, i_t, o_t = await allm_call(llm, system, prompt)
            total_in += i_t; total_out += o_t
            return tname, extract_json(resp)

    tasks = [map_table(n, a) for n, a in source_analyses.items()]
    results = await asyncio.gather(*tasks)

    table_dv_mappings = {name: data for name, data in results}
    return dv_model, table_dv_mappings, total_in, total_out


def target_expert_agent(state: PipelineState) -> dict:
    """Target Expert: DV2.0 model önerisi (paralel)."""
    print(f"\n🏗️  Target Expert: Data Vault model üretiliyor...")

    dv_model, table_dv_mappings, in_tok, out_tok = asyncio.run(
        _target_expert_parallel(
            state['config'], state['metadata'], state['profile'],
            state['source_analyses'],
        )
    )

    return {
        'dv_model': dv_model,
        'table_dv_mappings': table_dv_mappings,
        'total_input_tokens': state['total_input_tokens'] + in_tok,
        'total_output_tokens': state['total_output_tokens'] + out_tok,
    }


# --------------------------------------------------------------------------
# MAPPING AGENT — Paralel eşleştirme
# --------------------------------------------------------------------------

async def _mapping_agent_parallel(config: dict, metadata: dict,
                                   source_analyses: dict,
                                   table_dv_mappings: dict) -> tuple[list, list, list, list, bool, str, int, int]:
    """Per-table mapping + business rules paralel üret."""
    llm = get_llm(config)
    sem = asyncio.Semaphore(_get_max_concurrent(config))
    agent_cfg = config.get('agent_pipeline', {}).get('agents', {}).get('mapping_agent', {})

    business_ctx = config.get('semantic_catalog', {}).get('business_context', {})
    system = MAPPING_AGENT_SYSTEM.format(
        business_domain=business_ctx.get('domain', 'Bilinmiyor'),
    )

    total_in, total_out = 0, 0

    # 1) Per-table mapping (paralel)
    async def map_table(tname: str) -> dict:
        nonlocal total_in, total_out
        analysis = source_analyses[tname]
        dv_mapping = table_dv_mappings.get(tname, {})
        async with sem:
            print(f"  📎 {tname}...")
            prompt = build_mapping_prompt(tname, analysis, dv_mapping)
            resp, i_t, o_t = await allm_call(llm, system, prompt)
            total_in += i_t; total_out += o_t
            return extract_json(resp)

    print(f"  🔄 Per-table eşleştirme paralel yapılıyor ({len(source_analyses)} tablo)...")
    tasks = [map_table(n) for n in source_analyses]
    mapping_results_raw = await asyncio.gather(*tasks)

    mapping_results = []
    needs_clarification = False
    clarification_request = ''

    for result in mapping_results_raw:
        if isinstance(result, dict):
            mapping_results.append(result)
            if result.get('needs_clarification', False):
                needs_clarification = True
                tname = result.get('table_name', '?')
                clarification_request += f"\n[{tname}]: {result.get('clarification_details', '')}"

    # 2) Business rules + quality rules + PII (tek çağrı)
    business_rules = []
    quality_rules = []
    pii_inventory = []

    if agent_cfg.get('include_business_rules', True) or agent_cfg.get('include_quality_rules', True):
        print(f"  📋 İş kuralları ve kalite kuralları üretiliyor...")
        all_summaries = []
        for tname, analysis in source_analyses.items():
            desc = analysis.get('table_description', {})
            all_summaries.append({
                'table_name': tname,
                'business_entity': desc.get('business_entity', ''),
                'columns': analysis.get('column_semantics', []),
            })

        relationships = metadata.get('relationship_graph', {}).get('edges', [])
        rules_prompt = build_business_rules_prompt(all_summaries, relationships)
        rules_resp, i_t, o_t = await allm_call(llm, system, rules_prompt)
        total_in += i_t; total_out += o_t
        rules_data = extract_json(rules_resp)

        if isinstance(rules_data, dict):
            business_rules = rules_data.get('business_rules', [])
            quality_rules = rules_data.get('quality_rules', [])
            pii_inventory = rules_data.get('pii_inventory', [])

    return (mapping_results, business_rules, quality_rules, pii_inventory,
            needs_clarification, clarification_request, total_in, total_out)


def mapping_agent(state: PipelineState) -> dict:
    """Mapping Agent: Source ↔ Target eşleştirme (paralel)."""
    print(f"\n🔄 Mapping Agent: Eşleştirme yapılıyor...")

    (mapping_results, business_rules, quality_rules, pii_inventory,
     needs_clarification, clarification_request, in_tok, out_tok) = asyncio.run(
        _mapping_agent_parallel(
            state['config'], state['metadata'],
            state['source_analyses'], state['table_dv_mappings'],
        )
    )

    return {
        'mapping_results': mapping_results,
        'business_rules': business_rules,
        'quality_rules': quality_rules,
        'pii_inventory': pii_inventory,
        'needs_clarification': needs_clarification,
        'clarification_request': clarification_request,
        'iteration_count': state['iteration_count'] + 1,
        'total_input_tokens': state['total_input_tokens'] + in_tok,
        'total_output_tokens': state['total_output_tokens'] + out_tok,
    }


# --------------------------------------------------------------------------
# FEEDBACK + ASSEMBLE
# --------------------------------------------------------------------------

def should_clarify(state: PipelineState) -> str:
    """Feedback loop: netleştirme gerekiyor mu?"""
    max_rounds = (state['config']
                  .get('agent_pipeline', {})
                  .get('agents', {})
                  .get('mapping_agent', {})
                  .get('max_clarification_rounds', 2))

    if state['needs_clarification'] and state['iteration_count'] < max_rounds:
        print(f"\n🔄 Netleştirme gerekli (iterasyon {state['iteration_count']}/{max_rounds})")
        print(f"   Detay: {state['clarification_request'][:200]}")
        return 'source_expert_revisit'
    return 'assemble_output'


def source_expert_revisit(state: PipelineState) -> dict:
    """Source Expert yeniden değerlendirme (seçici feedback loop)."""
    # Netleştirme gereken tabloları parse et: "[table_name]: ..." formatından
    import re as _re
    tables_needing_revisit = _re.findall(r'\[(\w+)\]:', state.get('clarification_request', ''))
    # Eğer parse edemediyse tüm tabloları yeniden analiz et (fallback)
    if not tables_needing_revisit:
        tables_needing_revisit = list(state.get('tables_to_process', []))

    print(f"\n🔍 Source Expert: Seçici feedback — {len(tables_needing_revisit)}/{len(state.get('tables_to_process', []))} tablo yeniden analiz edilecek")
    print(f"   Tablolar: {', '.join(tables_needing_revisit)}")

    return {
        'tables_to_reanalyze': tables_needing_revisit,
        'needs_clarification': False,
        'clarification_request': '',
    }


def assemble_output(state: PipelineState) -> dict:
    """Tüm sonuçları Şablon 03 formatına birleştir."""
    config = state['config']
    business_ctx = config.get('semantic_catalog', {}).get('business_context', {})
    metadata = state['metadata']
    source_analyses = state['source_analyses']
    table_dv_mappings = state['table_dv_mappings']
    mapping_results = state['mapping_results']

    mapping_by_table = {}
    for m in mapping_results:
        if isinstance(m, dict):
            mapping_by_table[m.get('table_name', '')] = m

    catalog_tables = []
    for table_meta in metadata.get('tables', []):
        tname = table_meta['table_name']
        analysis = source_analyses.get(tname, {})
        mapping = mapping_by_table.get(tname, {})
        dv_mapping = table_dv_mappings.get(tname, {})
        table_desc = analysis.get('table_description', {})

        columns = mapping.get('columns', [])
        if not columns:
            columns = analysis.get('column_semantics', [])

        catalog_entry = {
            'table_name': tname,
            'business_description': table_desc.get('business_description', ''),
            'business_entity': table_desc.get('business_entity', ''),
            'entity_description': table_desc.get('entity_description', ''),
            'grain_description': table_desc.get('grain_description', ''),
            'source_system': table_desc.get('source_system_guess', ''),
            'update_pattern': table_desc.get('update_pattern', ''),
            'soft_delete_column': table_desc.get('soft_delete_column'),
            'cdc_column': table_desc.get('cdc_column'),
            'columns': columns,
            'dw_mapping': mapping.get('dw_mapping', dv_mapping),
        }
        catalog_tables.append(catalog_entry)

    llm_cfg = config.get('agent_pipeline', {}).get('llm', {})
    catalog = {
        'catalog_metadata': {
            'generated_at': datetime.now(timezone.utc).isoformat(),
            'source_database': metadata.get('extraction_metadata', {}).get('source_database', ''),
            'llm_provider': llm_cfg.get('provider', 'openrouter'),
            'llm_model': llm_cfg.get('model', ''),
            'generation_cost_usd': _estimate_cost(
                state['total_input_tokens'], state['total_output_tokens'],
            ),
            'total_tokens': {
                'input': state['total_input_tokens'],
                'output': state['total_output_tokens'],
            },
            'human_review_status': 'pending',
            'catalog_version': '1.0.0-draft',
            'target_dw_methodology': 'data_vault_2.0',
            'pipeline_mode': 'multi_agent',
            'business_context': business_ctx,
        },
        'tables': catalog_tables,
        'suggested_data_vault': state['dv_model'],
        'cross_table_business_rules': state['business_rules'],
        'pii_inventory': state['pii_inventory'],
        'suggested_quality_rules': state['quality_rules'],
    }

    output_file = (config.get('agent_pipeline', {}).get('output_file')
                   or config.get('semantic_catalog', {}).get('output_file', 'outputs/03_semantic_catalog.yaml'))
    os.makedirs(os.path.dirname(output_file) if os.path.dirname(output_file) else '.', exist_ok=True)

    with open(output_file, 'w', encoding='utf-8') as f:
        yaml.dump(catalog, f, default_flow_style=False, allow_unicode=True, sort_keys=False)

    print(f"\n✅ Semantik katalog üretildi (multi-agent, paralel)")
    print(f"   Tablo: {len(catalog_tables)}")
    print(f"   İş kuralı: {len(state['business_rules'])}")
    print(f"   Kalite kuralı: {len(state['quality_rules'])}")
    print(f"   PII envanteri: {len(state['pii_inventory'])} tablo")
    print(f"   Token: {state['total_input_tokens']:,} giriş + {state['total_output_tokens']:,} çıkış")
    print(f"   Tahmini maliyet: ${catalog['catalog_metadata']['generation_cost_usd']}")
    print(f"   İterasyon: {state['iteration_count']}")
    print(f"📁 Çıktı: {output_file}")

    return {}


# ============================================================================
# YARDIMCI FONKSİYONLAR
# ============================================================================

def _find_best_bk(column_semantics: list) -> str:
    for col in column_semantics:
        if col.get('semantic_type') == 'natural_business_key':
            return col.get('column_name', '')
    for col in column_semantics:
        if col.get('semantic_type') == 'alternate_business_key':
            return col.get('column_name', '')
    return '(tespit edilemedi)'


def _estimate_cost(input_tokens: int, output_tokens: int) -> float:
    input_cost = input_tokens / 1_000_000 * 0.1
    output_cost = output_tokens / 1_000_000 * 0.4
    return round(input_cost + output_cost, 4)


# ============================================================================
# GRAPH TANIMI
# ============================================================================

def build_graph(checkpointer=None):
    """LangGraph StateGraph'ı oluştur ve derle."""
    graph = StateGraph(PipelineState)

    graph.add_node('load_inputs', load_inputs)
    graph.add_node('source_expert_agent', source_expert_agent)
    graph.add_node('target_expert_agent', target_expert_agent)
    graph.add_node('mapping_agent', mapping_agent)
    graph.add_node('source_expert_revisit', source_expert_revisit)
    graph.add_node('assemble_output', assemble_output)

    graph.add_edge(START, 'load_inputs')
    graph.add_edge('load_inputs', 'source_expert_agent')
    graph.add_edge('source_expert_agent', 'target_expert_agent')
    graph.add_edge('target_expert_agent', 'mapping_agent')

    graph.add_conditional_edges(
        'mapping_agent',
        should_clarify,
        ['source_expert_revisit', 'assemble_output'],
    )

    # Feedback: revisit → source expert → target → mapping (tam döngü)
    graph.add_edge('source_expert_revisit', 'source_expert_agent')

    graph.add_edge('assemble_output', END)

    return graph.compile(checkpointer=checkpointer)


# ============================================================================
# CHECKPOINTING
# ============================================================================

def get_checkpointer(config: dict):
    """Config'e göre checkpointer oluştur."""
    cp_cfg = config.get('agent_pipeline', {}).get('checkpointing', {})
    if not cp_cfg.get('enabled', False):
        return None

    backend = cp_cfg.get('backend', 'sqlite')
    if backend == 'sqlite':
        from langgraph.checkpoint.sqlite import SqliteSaver
        import sqlite3
        db_path = cp_cfg.get('db_path', '.checkpoints/pipeline.db')
        os.makedirs(os.path.dirname(db_path) if os.path.dirname(db_path) else '.', exist_ok=True)
        conn = sqlite3.connect(db_path, check_same_thread=False)
        return SqliteSaver(conn)

    # Fallback: memory
    from langgraph.checkpoint.memory import MemorySaver
    return MemorySaver()


# ============================================================================
# ANA ÇALIŞTIRMA
# ============================================================================

def main():
    load_dotenv()

    parser = argparse.ArgumentParser(
        description='Multi-Agent LangGraph ile semantik katalog üretimi (paralel + checkpoint)'
    )
    parser.add_argument('--config', required=True, help='Config YAML')
    parser.add_argument('--metadata', required=True, help='Metadata YAML (Şablon 01)')
    parser.add_argument('--profile', required=True, help='Profile YAML (Şablon 02)')
    parser.add_argument('--output', default=None, help='Çıktı dosya yolu (opsiyonel)')
    parser.add_argument('--resume', action='store_true', help='Checkpoint\'ten devam et')
    parser.add_argument('--thread-id', default='default', help='Checkpoint thread ID')
    args = parser.parse_args()

    with open(args.config, 'r', encoding='utf-8') as f:
        config = yaml.safe_load(f)
    with open(args.metadata, 'r', encoding='utf-8') as f:
        metadata = yaml.safe_load(f)
    with open(args.profile, 'r', encoding='utf-8') as f:
        profile = yaml.safe_load(f)

    if args.output:
        config.setdefault('agent_pipeline', {})['output_file'] = args.output

    # Checkpointer
    checkpointer = get_checkpointer(config)
    app = build_graph(checkpointer=checkpointer)

    invoke_config = {}
    if checkpointer:
        invoke_config['configurable'] = {'thread_id': args.thread_id}
        if args.resume:
            print("🔄 Checkpoint'ten devam ediliyor...")
            # Checkpoint varsa state otomatik yüklenir
            # Sadece invoke'u çağırmak yeterli — LangGraph kaldığı node'dan devam eder
            state_snapshot = app.get_state(invoke_config)
            if state_snapshot and state_snapshot.values:
                print(f"   Mevcut state bulundu, kaldığı yerden devam ediyor...")
                app.invoke(None, invoke_config)
                return

    initial_state = {
        'metadata': metadata,
        'profile': profile,
        'config': config,
        'config_path': '',
        'metadata_path': '',
        'profile_path': '',
        'tables_to_process': [],
        'tables_to_reanalyze': [],
        'source_analyses': {},
        'dv_model': {},
        'table_dv_mappings': {},
        'mapping_results': [],
        'business_rules': [],
        'quality_rules': [],
        'pii_inventory': [],
        'needs_clarification': False,
        'clarification_request': '',
        'iteration_count': 0,
        'total_input_tokens': 0,
        'total_output_tokens': 0,
    }

    max_conc = _get_max_concurrent(config)
    print("=" * 70)
    print("  MULTI-AGENT SEMANTİK KATALOG ÜRETİCİ (LangGraph)")
    print(f"  Paralel: max {max_conc} eşzamanlı LLM çağrısı")
    print(f"  Checkpoint: {'SQLite' if checkpointer else 'Kapalı'}")
    print("=" * 70)

    start_time = time.time()
    app.invoke(initial_state, invoke_config)
    elapsed = time.time() - start_time

    print(f"\n⏱️  Toplam süre: {elapsed:.1f} saniye")


if __name__ == '__main__':
    main()
