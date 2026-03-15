# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

DW Automation automates the first step of data warehouse model creation: source database discovery, profiling, and semantic catalog generation. It is a 3-stage Python pipeline that connects to a source DB, extracts metadata, runs statistical profiling, and uses an LLM (Claude) to produce a business-level semantic catalog with Data Vault 2.0 mapping suggestions.

All content (comments, prompts, output) is in Turkish. The target DW methodology is Data Vault 2.0 with KVKK (Turkish GDPR) PII compliance.

## Pipeline Stages

The pipeline runs sequentially — each stage consumes the output of the previous one:

1. **extract_metadata.py** — Connects via SQLAlchemy, extracts DDL/FK/indexes/constraints → `outputs/01_metadata_raw.yaml`
2. **run_profiling.py** — Runs column-level statistical profiling (nulls, distributions, PII detection, key candidacy) → `outputs/02_data_profile.yaml`
3. **generate_semantic_catalog.py** — Sends metadata+profile to Claude API, produces business descriptions, semantic types, DV2 model suggestions → `outputs/03_semantic_catalog.yaml`

## Commands

```bash
# Install dependencies
pip install sqlalchemy psycopg2-binary pyyaml anthropic

# Required env vars
export DB_USER="..." DB_PASSWORD="..." ANTHROPIC_API_KEY="sk-ant-..."

# Copy and edit config
cp templates/00_config.yaml config.yaml

# Run pipeline stages in order
python scripts/extract_metadata.py --config config.yaml
python scripts/run_profiling.py --config config.yaml --metadata outputs/01_metadata_raw.yaml
python scripts/run_profiling.py --config config.yaml --metadata outputs/01_metadata_raw.yaml --output custom_path.yaml  # optional output override
python scripts/generate_semantic_catalog.py --config config.yaml --metadata outputs/01_metadata_raw.yaml --profile outputs/02_data_profile.yaml
```

## Architecture Notes

- **No shared library/module** — each script is self-contained with its own classes and `main()`. There are no imports between scripts; they communicate only through YAML files.
- **Config-driven** — `00_config.yaml` controls DB connection, table scope (include/exclude with regex), profiling parameters, LLM settings, and output paths. Scripts resolve `${ENV_VAR}` placeholders from environment.
- **Templates vs Outputs** — `templates/` contains YAML schema definitions (the "shape" of each output). `outputs/` contains actual generated data (not committed).
- **DB dialect** — Primary support is PostgreSQL (raw SQL queries use `pg_class`, `pg_total_relation_size`, `TABLESAMPLE`). Other dialects (MySQL, Oracle, MSSQL) have basic SQLAlchemy inspector support but PostgreSQL-specific profiling queries will fail.
- **LLM interaction** — `LLMClient` wraps the Anthropic SDK with retry/backoff. Prompts are chunked per-table then per-column (not a single large prompt). JSON extraction from LLM responses uses regex for ```json blocks with fallback to raw parse. Token usage and cost are tracked.
- **Prompt templates exist in two places**: hardcoded in `generate_semantic_catalog.py` (active code) and declaratively in `templates/04_llm_prompt_templates.yaml` (reference/documentation). The script uses its own hardcoded prompts, not the template file.
- **SQL injection risk** — Profiling queries use f-string interpolation with table/column names from the DB inspector. This is acceptable since values come from the DB's own metadata, not user input.
