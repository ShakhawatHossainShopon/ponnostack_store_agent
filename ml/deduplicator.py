"""ML-based cross-supplier product deduplication and best-supplier selector."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

from core.config import DEFAULT_MARGIN_PERCENT
from core.models import CanonicalProduct, SupplierOffer, UnifiedProduct

STOPWORDS = {
    "for", "men", "mens", "women", "the", "and", "with", "in", "of", "bd",
    "bangladesh", "new", "best", "high", "quality", "original", "special",
    "black", "white", "navy", "blue", "silver", "olive", "m", "l", "xl", "xxl",
}


def _tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"[^a-z0-9]+", " ", text.lower())
    return [t for t in cleaned.split() if t and t not in STOPWORDS]


def _char_ngrams(text: str, n: int = 3) -> list[str]:
    s = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", text.lower())).strip()
    if len(s) < n:
        return [s] if s else []
    return [s[i : i + n] for i in range(len(s) - n + 1)]


def _cosine_similarity(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    dot = sum(a[k] * b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def compute_product_similarity(p1: CanonicalProduct, p2: CanonicalProduct) -> float:
    """Compute weighted ML similarity (word + char-ngram + category match)."""
    if p1.category.lower() != p2.category.lower():
        return 0.0

    t1 = _tokenize(p1.title)
    t2 = _tokenize(p2.title)
    set1, set2 = set(t1), set(t2)
    jaccard = len(set1 & set2) / max(1, len(set1 | set2))

    vec1 = Counter(t1) + Counter(_char_ngrams(p1.title, 3))
    vec2 = Counter(t2) + Counter(_char_ngrams(p2.title, 3))
    cosine = _cosine_similarity(vec1, vec2)

    brand_bonus = 0.08 if (p1.brand and p2.brand and p1.brand.lower() == p2.brand.lower()) else 0.0
    return min(1.0, 0.55 * cosine + 0.45 * jaccard + brand_bonus)


def deduplicate_and_select_winners(
    products: list[CanonicalProduct],
    similarity_threshold: float = 0.58,
    margin_percent: float = DEFAULT_MARGIN_PERCENT,
) -> tuple[list[UnifiedProduct], int, int]:
    """Group duplicate products across suppliers, filter OOS, pick cheapest in-stock winner."""
    clusters: list[list[CanonicalProduct]] = []

    for prod in products:
        placed = False
        for cluster in clusters:
            rep = cluster[0]
            # Never merge two items from the exact same supplier
            if any(existing.supplier_id == prod.supplier_id for existing in cluster):
                continue
            if compute_product_similarity(rep, prod) >= similarity_threshold:
                cluster.append(prod)
                placed = True
                break
        if not placed:
            clusters.append([prod])

    unified_list: list[UnifiedProduct] = []
    duplicates_merged = 0
    out_of_stock_skipped = 0

    for cluster in clusters:
        if len(cluster) > 1:
            duplicates_merged += len(cluster) - 1

        in_stock = [p for p in cluster if p.total_stock > 0 and p.base_price > 0]
        if not in_stock:
            out_of_stock_skipped += 1
            continue

        # Best supplier = lowest cost price, tie-breaker highest stock
        ranked_offers = sorted(in_stock, key=lambda p: (p.base_price, -p.total_stock))
        winner = ranked_offers[0]

        # Pick richest variants/images/attributes from the cluster
        best_variants = max(in_stock, key=lambda p: len(p.variants)).variants
        merged_images: list[str] = []
        merged_attrs: dict[str, str] = {}
        for item in ranked_offers:
            for img in item.images:
                if img and img not in merged_images:
                    merged_images.append(img)
            for k, v in item.attributes.items():
                if k not in merged_attrs and v:
                    merged_attrs[k] = v

        backups = [
            SupplierOffer(
                supplier_id=o.supplier_id,
                supplier_name=o.supplier_name,
                supplier_product_id=o.supplier_product_id,
                supplier_product_url=o.supplier_product_url,
                cost_price=o.base_price,
                total_stock=o.total_stock,
                variants_count=len(o.variants),
            )
            for o in ranked_offers[1:]
        ]

        selling_price = round(winner.base_price * (1.0 + margin_percent / 100.0), -1)
        uid_seed = f"{winner.category}:{winner.title.lower()}"
        unified_id = "PS-" + hashlib.sha1(uid_seed.encode("utf-8")).hexdigest()[:10].upper()

        unified_list.append(
            UnifiedProduct(
                unified_id=unified_id,
                title=winner.title,
                category=winner.category,
                brand=winner.brand,
                winner_supplier_id=winner.supplier_id,
                winner_supplier_name=winner.supplier_name,
                winner_supplier_url=winner.supplier_product_url,
                cost_price=winner.base_price,
                selling_price=selling_price,
                total_stock=winner.total_stock,
                images=merged_images,
                description=winner.description,
                variants=best_variants,
                attributes=merged_attrs,
                backup_suppliers=backups,
                supplier_count=len(in_stock),
            )
        )

    return unified_list, duplicates_merged, out_of_stock_skipped
