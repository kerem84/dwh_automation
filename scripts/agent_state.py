"""
===========================================================================
AGENT STATE — Multi-Agent Pipeline Durum Tanımları
===========================================================================
LangGraph StateGraph için PipelineState TypedDict tanımı.
Tüm agent node'ları bu state üzerinden haberleşir.
===========================================================================
"""

from typing import TypedDict


class PipelineState(TypedDict):
    # Girdiler (dosya yolları — Studio'dan kullanım için)
    config_path: str                            # config YAML yolu
    metadata_path: str                          # 01_metadata_raw.yaml yolu
    profile_path: str                           # 02_data_profile.yaml yolu

    # Girdiler (yüklenen veriler)
    metadata: dict                              # 01_metadata_raw.yaml
    profile: dict                               # 02_data_profile.yaml
    config: dict

    # İşlem kontrolü
    tables_to_process: list[str]
    tables_to_reanalyze: list[str]          # Seçici feedback: sadece bu tablolar yeniden analiz edilir

    # Source Expert çıktıları
    source_analyses: dict[str, dict]            # table_name → TableAnalysis

    # Target Expert çıktıları
    dv_model: dict                              # {hubs, links, satellites}
    table_dv_mappings: dict[str, dict]          # table_name → DV mapping

    # Mapping Agent çıktıları
    mapping_results: list[dict]                 # final per-table MappingEntry
    business_rules: list[dict]
    quality_rules: list[dict]
    pii_inventory: list[dict]

    # Feedback loop
    needs_clarification: bool
    clarification_request: str
    iteration_count: int

    # Token tracking
    total_input_tokens: int
    total_output_tokens: int
