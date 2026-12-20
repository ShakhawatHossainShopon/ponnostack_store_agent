# PonnoStack Store Agent (`v1.0.0`)

Minimal agent boilerplate for **ponnostack.shop** — fetches live categories from the 4 dropshippers (`DropShop BD`, `Uddoog Hub`, `Reseller Express BD`, `Gadget Bazaar BD`) with no sandbox data.

## Endpoints (`:5070`)
- `GET /health` — Agent health & active supplier count
- `GET /suppliers` — Supplier configuration status
- `POST /categories/fetch` — Fetch categories from all 4 suppliers & push to `PonnoStack_Store`
- `GET /categories` — List saved categories from SQLite

## Commands
```powershell
.\venv\Scripts\pip install -r requirements.txt
.\venv\Scripts\python cli.py fetch
.\venv\Scripts\python cli.py list
.\venv\Scripts\python cli.py serve
```
