"""BD Market Demand Ranking Engine (YouTube-style category-wise smart ranking)."""

from __future__ import annotations

import json
import re
from typing import Any

from core.config import GEMINI_API_KEY, GEMINI_MODEL
from core.models import UnifiedProduct

BD_DEMAND_KEYWORDS: dict[str, float] = {
    "cotton": 8.0,
    "eid": 10.0,
    "panjabi": 9.0,
    "oxford": 7.0,
    "oversized": 10.0,
    "drop shoulder": 10.0,
    "anc": 9.0,
    "tws": 8.0,
    "wireless": 7.0,
    "fast charging": 8.0,
    "waterproof": 7.0,
    "warranty": 8.0,
    "amoled": 8.0,
    "bluetooth calling": 7.0,
}


def _heuristic_bd_score(p: UnifiedProduct) -> tuple[float, str]:
    """Compute deterministic BD market demand score (0-100) from supply & trend signals."""
    score = 45.0
    reasons: list[str] = []

    # Multi-supplier availability proves high BD market demand
    if p.supplier_count >= 2:
        bonus = min(20.0, (p.supplier_count - 1) * 12.0)
        score += bonus
        reasons.append(f"Carried by {p.supplier_count} BD suppliers")

    # Stock depth & variant completeness
    if p.total_stock >= 40:
        score += 10.0
        reasons.append("Strong stock depth")
    elif p.total_stock >= 20:
        score += 5.0

    if len(p.variants) >= 2:
        score += 6.0
        reasons.append(f"{len(p.variants)} variants ready")

    # Sweet-spot BD COD pricing (300 - 1500 BDT)
    if 300 <= p.selling_price <= 1500:
        score += 8.0
        reasons.append("BD COD sweet-spot price")

    text = f"{p.title} {p.description}".lower()
    kw_hits = [kw for kw, pts in BD_DEMAND_KEYWORDS.items() if kw in text]
    if kw_hits:
        score += min(15.0, sum(BD_DEMAND_KEYWORDS[k] for k in kw_hits) * 0.5)
        reasons.append("Trending BD keywords: " + ", ".join(kw_hits[:3]))

    return min(99.0, round(score, 1)), " | ".join(reasons) or "Standard BD catalog fit"


def rank_products_for_bd_market(products: list[UnifiedProduct]) -> list[UnifiedProduct]:
    """Rank unified products by Bangladesh market demand (Gemini + heuristic signals)."""
    if not products:
        return products

    # Always compute baseline deterministic scores first
    for p in products:
        score, reason = _heuristic_bd_score(p)
        p.market_demand_score = score
        p.demand_reason = reason

    # If Gemini API key is configured, refine scores with BD market intelligence
    if GEMINI_API_KEY:
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=GEMINI_API_KEY)
            compact = [
                {
                    "unified_id": p.unified_id,
                    "title": p.title,
                    "category": p.category,
                    "selling_price_bdt": p.selling_price,
                    "supplier_count": p.supplier_count,
                    "total_stock": p.total_stock,
                }
                for p in products
            ]
            prompt = (
                "You are a Bangladesh e-commerce market analyst. Score each product (0-100) "
                "for current Bangladesh buyer demand & COD conversion potential within its category. "
                "Return ONLY valid JSON array: "
                '[{"unified_id": "...", "score": 88.5, "reason": "short 1-line BD reason"}].\n\n'
                f"Products:\n{json.dumps(compact, ensure_ascii=False)}"
            )
            resp = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
            raw_text = (resp.text or "").strip()
            raw_text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text, flags=re.IGNORECASE | re.DOTALL).strip()
            parsed: list[dict[str, Any]] = json.loads(raw_text)
            by_id = {str(item["unified_id"]): item for item in parsed if "unified_id" in item}
            for p in products:
                if p.unified_id in by_id:
                    ai_score = float(by_id[p.unified_id].get("score", p.market_demand_score))
                    p.market_demand_score = round(0.65 * ai_score + 0.35 * p.market_demand_score, 1)
                    ai_reason = str(by_id[p.unified_id].get("reason", "")).strip()
                    if ai_reason:
                        p.demand_reason = f"[AI] {ai_reason}"
        except Exception:
            # Keep deterministic BD demand scores seamlessly on any API/network error
            pass

    return sorted(products, key=lambda p: (-p.market_demand_score, -p.supplier_count, p.selling_price))
