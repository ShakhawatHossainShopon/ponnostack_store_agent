# PonnoStack Store Agent (`v1.0.0`)

Multi-Dropshipper AI/ML Aggregation, Variant Normalization & BD Market Demand Ranking Agent for **ponnostack.shop**.

## Architecture
- `adapters/` — Code-managed dropshipper API adapters (`DropShopBDAdapter`, `UddoogHubAdapter`, `ResellerExpressAdapter`, `GadgetBazaarBDAdapter`). Add or remove suppliers cleanly in `adapters/registry.py`.
- `core/models.py` & `core/extractor.py` — Canonical Product + Dynamic Variants (`Color`, `Size`, `Edition`, etc.) + Dynamic Attributes JSON + messy-title extraction.
- `ml/deduplicator.py` — Cross-supplier ML deduplication, out-of-stock filtering, lowest-cost in-stock winner selection, and ranked fallback suppliers.
- `ai/market_ranker.py` — Bangladesh Market Demand Ranking (YouTube-style category-wise ranking using Gemini + BD market signals).
- `services/scheduler_service.py` — Scheduled 10:00 AM & 10:00 PM BDT sync jobs.

## Running on Main PC (Normal Commands)
```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt

# 1) Run full pipeline manually once:
.\venv\Scripts\python cli.py sync

# 2) Inspect ranked products:
.\venv\Scripts\python cli.py list
.\venv\Scripts\python cli.py list --category Shirts

# 3) Run FastAPI server + 10AM/10PM scheduler (port 5070):
.\venv\Scripts\python cli.py serve
```

## Future Integration with Core-VPS (on Laptop)
1. `git pull` on the Laptop into `C:\ponnostack-store-agent`.
2. Register `ponnostack_store_agent` in `Core-VPS` (`port 5070`, health URL `http://127.0.0.1:5070/health`, entrypoint `python main.py`).
3. Core-VPS can cleanly Start / Restart / Stop it with graceful APScheduler shutdown.

## Release Logs
- **v1.0.0 (2026-12-20):** Initial release — 4 BD dropshipper adapters, Canonical Variant & Attribute Extractor, ML Deduplicator with best-supplier + fallback selection, BD Market Demand Ranker, SQLite WAL storage, CLI + Core-VPS-ready FastAPI (`:5070`) + 10AM/10PM BDT scheduler.
