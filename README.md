# DW Automation — Kaynak Keşfi, Profilleme ve Semantik Katalog

## Genel Bakış

Bu proje, veri ambarı modeli oluşturma sürecinin ilk adımını otomatikleştirir:
kaynak veritabanını anlama, profilleme ve Data Vault 2.0 semantik katalog üretimi.

İki mod desteklenir:
- **Basit mod** — Tek LLM akışı (`generate_semantic_catalog.py`)
- **Multi-Agent mod** — 3 uzman agent'ın LangGraph ile işbirliği (`generate_semantic_catalog_agents.py`)

## Pipeline Akışı

```
┌─────────────────┐     ┌─────────────────┐     ┌──────────────────────────────┐
│  1.1 Metadata    │────▶│  1.2 Profiling   │────▶│  1.3 Semantik Katalog        │
│  Çıkarımı        │     │  (İstatistik)    │     │                              │
│  extract_        │     │  run_            │     │  ┌─ Basit: generate_semantic_ │
│  metadata.py     │     │  profiling.py    │     │  │  catalog.py                │
│                  │     │                  │     │  │                            │
│                  │     │                  │     │  └─ Agent: generate_semantic_ │
│                  │     │                  │     │     catalog_agents.py         │
└────────┬─────────┘     └────────┬─────────┘     └──────────────┬───────────────┘
         │                        │                               │
         ▼                        ▼                               ▼
  01_metadata_raw.yaml   02_data_profile.yaml        03_semantic_catalog.yaml
```

## Multi-Agent Mimari (LangGraph)

```
START → load_inputs → source_expert → target_expert → mapping_agent → should_clarify?
                           ↑                                               │
                           └──── source_expert_revisit ◄── YES (iter<2) ───┘
                                                           │
                                                      NO → assemble_output → END
```

**3 Uzman Agent:**
- **Source Expert** — Kaynak sistem analisti: tablo amacı, kolon semantikleri, BK tespiti
- **Target Expert** — DV 2.0 metodoloji uzmanı: hub/link/satellite tasarımı
- **Mapping Agent** — Entegrasyon uzmanı: source↔target eşleştirme, iş kuralları, PII envanteri

**Performans Optimizasyonları:**
- Paralel LLM çağrıları (asyncio + semaphore)
- Küçük tablo gruplama (tek çağrıda tablo tanımı + kolon semantikleri)
- Seçici feedback loop (sadece sorunlu tablolar yeniden analiz edilir)
- SQLite checkpointing (kaldığı yerden devam)

## Dosya Yapısı

```
dw_automation/
├── .env                                   # API key'ler (gitignore)
├── templates/
│   ├── 00_config.yaml                     # Pipeline yapılandırması
│   ├── 01_metadata_raw_template.yaml      # Şablon 01: Ham metadata
│   ├── 02_data_profile_template.yaml      # Şablon 02: Profiling sonuçları
│   ├── 03_semantic_catalog_template.yaml  # Şablon 03: Semantik katalog (604 satır)
│   ├── 04_llm_prompt_templates.yaml       # LLM prompt şablonları (P01-P05)
│   └── 05_step1_summary_report_template.md
│
├── scripts/
│   ├── extract_metadata.py                # Adım 1.1: Metadata çıkarımı
│   ├── run_profiling.py                   # Adım 1.2: Data profiling
│   ├── dialect_helpers.py                 # DB dialect yardımcıları
│   ├── generate_semantic_catalog.py       # Adım 1.3: Semantik katalog (basit mod)
│   ├── generate_semantic_catalog_agents.py # Adım 1.3A: Multi-agent pipeline
│   ├── agent_state.py                     # PipelineState TypedDict
│   └── agent_prompts.py                   # 3 agent'ın prompt şablonları
│
├── tests/
│   ├── docker-compose.yaml                # PG + MSSQL + Oracle test ortamı
│   ├── init_pg.sql                        # PostgreSQL test verileri
│   ├── init_mssql.sql                     # MSSQL test verileri
│   ├── init_oracle.sql                    # Oracle test verileri
│   ├── test_config_pg.yaml                # PG test config'i
│   └── outputs/                           # Test çıktıları
│
├── .checkpoints/                          # SQLite checkpoint DB (gitignore)
├── outputs/                               # Üretilen çıktılar (gitignore)
└── langgraph.json                         # LangGraph Studio config
```

## Hızlı Başlangıç

### Gereksinimler

```bash
# Temel (basit mod)
pip install sqlalchemy psycopg2-binary pyyaml anthropic

# Multi-agent mod
pip install langgraph langchain-openai langchain-core python-dotenv \
            langgraph-checkpoint-sqlite aiosqlite
```

### 1. Ortam değişkenlerini ayarla

```bash
# .env dosyası oluştur
cat > .env << 'EOF'
OPENROUTER_API_KEY=sk-or-v1-...
LANGSMITH_API_KEY=lsv2_pt_...
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=dw-automation-agents
EOF
```

### 2. Config dosyasını düzenle

```bash
cp templates/00_config.yaml config.yaml
# config.yaml dosyasında veritabanı bilgilerini güncelle
```

### 3. Pipeline'ı çalıştır

```bash
# Adım 1.1: Metadata çıkarımı
python scripts/extract_metadata.py --config config.yaml

# Adım 1.2: Data profiling
python scripts/run_profiling.py \
  --config config.yaml \
  --metadata outputs/01_metadata_raw.yaml

# Adım 1.3A: Multi-agent semantik katalog (önerilen)
python scripts/generate_semantic_catalog_agents.py \
  --config config.yaml \
  --metadata outputs/01_metadata_raw.yaml \
  --profile outputs/02_data_profile.yaml

# Adım 1.3: Basit mod (Anthropic API direkt)
python scripts/generate_semantic_catalog.py \
  --config config.yaml \
  --metadata outputs/01_metadata_raw.yaml \
  --profile outputs/02_data_profile.yaml
```

### 4. Checkpoint'ten devam (hata sonrası)

```bash
python scripts/generate_semantic_catalog_agents.py \
  --config config.yaml \
  --metadata outputs/01_metadata_raw.yaml \
  --profile outputs/02_data_profile.yaml \
  --thread-id my-run-1 --resume
```

## Agent Pipeline Config

`00_config.yaml` içindeki `agent_pipeline` bölümü:

```yaml
agent_pipeline:
  enabled: true
  max_concurrent: 5              # Paralel LLM çağrı sayısı
  small_table_threshold: 10      # Bu kadar kolon → birleşik analiz (1 çağrı)
  llm:
    provider: "openrouter"
    base_url: "https://openrouter.ai/api/v1"
    model: "minimax/minimax-m2.5"
    temperature: 0.0
    max_retries: 3
  agents:
    source_expert:
      max_columns_per_batch: 20
    target_expert:
      methodology: "data_vault_2.0"
      include_pii_satellites: true
    mapping_agent:
      max_clarification_rounds: 2
      include_business_rules: true
      include_quality_rules: true
  checkpointing:
    enabled: true
    backend: "sqlite"
    db_path: ".checkpoints/pipeline.db"
```

## LangGraph Studio

Görsel arayüzden interaktif çalıştırma:

```bash
pip install "langgraph-cli[inmem]"
langgraph dev
```

Studio input:
```json
{
  "config_path": "tests/test_config_pg.yaml",
  "metadata_path": "tests/outputs/pg_01_metadata.yaml",
  "profile_path": "tests/outputs/pg_02_profile.yaml"
}
```

## Çıktı Formatı (Şablon 03)

Multi-agent pipeline aşağıdaki bölümleri üretir:

| Bölüm | Üreten Agent | İçerik |
|-------|-------------|--------|
| `catalog_metadata` | Pipeline | LLM model, maliyet, token kullanımı |
| `tables[].business_description` | Source Expert | Tablo iş tanımları (Türkçe) |
| `tables[].columns[]` | Source + Mapping | Kolon semantikleri, DW rolleri |
| `tables[].dw_mapping` | Target Expert | Per-tablo hub/link/satellite mapping |
| `suggested_data_vault` | Target Expert | Global DV 2.0 model |
| `cross_table_business_rules` | Mapping Agent | Çapraz tablo iş kuralları |
| `pii_inventory` | Mapping Agent | KVKK PII envanteri |
| `suggested_quality_rules` | Mapping Agent | Veri kalitesi kuralları |

## Desteklenen Veritabanları

| Veritabanı | Metadata | Profiling | Test |
|-----------|:-------:|:---------:|:----:|
| PostgreSQL | Tam | Tam | Docker |
| SQL Server | Tam | Tam | Docker |
| Oracle | Tam | Tam | Docker |
| MySQL / MariaDB | Temel | Temel | - |

## Notlar

- Tüm içerik (prompt, çıktı, açıklamalar) Türkçe'dir.
- Hedef DW metodolojisi: Data Vault 2.0 + KVKK PII uyumluluğu.
- LLM provider: OpenRouter üzerinden farklı modeller kullanılabilir.
- Tüm çıktılar insan gözden geçirmesi için tasarlanmıştır (`human_review_status: pending`).
