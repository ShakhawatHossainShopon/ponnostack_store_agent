"""Cross-supplier & smart same-supplier (Name + Price) variant merging engine."""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import math
import re

from core.models import RawProduct, SupplierOffer, UnifiedProduct

STOPWORDS = {
    "for", "men", "mens", "women", "womens", "the", "and", "with", "in", "of", "bd",
    "bangladesh", "new", "best", "high", "quality", "original", "premium", "special",
    "stylish", "latest", "collection", "price", "size", "color", "set", "pcs",
}


def _norm_exact_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u0980-\u09ff]+", " ", (text or "").lower())).strip()


def _tokenize(text: str) -> list[str]:
    cleaned = re.sub(r"[^\w\u0980-\u09ff]+", " ", (text or "").lower())
    return [t for t in cleaned.split() if len(t) > 1 and t not in STOPWORDS]


def _char_ngrams(text: str, n: int = 3) -> list[str]:
    s = re.sub(r"\s+", " ", re.sub(r"[^\w\u0980-\u09ff ]+", " ", (text or "").lower())).strip()
    if len(s) < n:
        return [s] if s else []
    return [s[i : i + n] for i in range(len(s) - n + 1)]


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def product_similarity(p1: RawProduct, p2: RawProduct) -> float:
    if p1.unified_category_slug != p2.unified_category_slug:
        return 0.0
    t1 = _tokenize(p1.clean_name)
    t2 = _tokenize(p2.clean_name)
    if not t1 or not t2:
        return 0.0
    s1, s2 = set(t1), set(t2)
    jaccard = len(s1 & s2) / max(1, len(s1 | s2))
    if jaccard < 0.35:
        return jaccard
    v1 = Counter(t1) + Counter(_char_ngrams(p1.clean_name, 3))
    v2 = Counter(t2) + Counter(_char_ngrams(p2.clean_name, 3))
    cos = _cosine(v1, v2)
    return 0.55 * cos + 0.45 * jaccard


def _pid_num(p: RawProduct) -> int:
    raw = str(p.supplier_product_id or p.sku or "")
    m = re.search(r"(\d+)$", raw)
    return int(m.group(1)) if m else 0


def _offer_sort_key(p: RawProduct) -> tuple[int, int, float, int, str]:
    """Best winner priority: in-stock first, priced (>0) first, lowest wholesale price first, newest PID first."""
    return (
        0 if p.in_stock else 1,
        0 if p.wholesale_price > 0 else 1,
        p.wholesale_price if p.wholesale_price > 0 else 999999.0,
        -_pid_num(p),
        p.supplier_id,
    )


def _collapse_same_supplier_variants(raw_products: list[RawProduct]) -> tuple[list[RawProduct], int]:
    """
    Smart Option A: Merge identical-title + identical-price products within the same supplier
    into 1 listing with selectable color/design Option 1..N variants.
    Products with different prices stay SEPARATE (zero cross-price loss).
    """
    groups: dict[tuple[str, str, str, int, int], list[RawProduct]] = {}
    for p in raw_products:
        key = (
            p.supplier_id,
            p.unified_category_slug,
            _norm_exact_key(p.clean_name),
            round(float(p.wholesale_price)),
            round(float(p.retail_price)),
        )
        groups.setdefault(key, []).append(p)

    collapsed: list[RawProduct] = []
    same_supplier_merged = 0

    for group in groups.values():
        if len(group) == 1:
            collapsed.append(group[0])
            continue

        same_supplier_merged += len(group) - 1
        ranked = sorted(group, key=_offer_sort_key)
        base = ranked[0].model_copy(deep=True)

        merged_images: list[str] = []
        design_variants: list[dict] = list(base.variants)
        best_desc = base.description
        any_in_stock = False

        for idx, item in enumerate(ranked, start=1):
            if item.in_stock:
                any_in_stock = True
            if len(item.description) > len(best_desc):
                best_desc = item.description
            for img in item.images:
                if img and img not in merged_images:
                    merged_images.append(img)
            design_variants.append(
                {
                    "type": "design_variant",
                    "label": f"Option {idx}",
                    "sku": item.sku or item.supplier_product_id,
                    "image": item.images[0] if item.images else "",
                    "url": item.product_url,
                    "wholesale_price": item.wholesale_price,
                    "retail_price": item.retail_price,
                    "in_stock": item.in_stock,
                }
            )

        base.images = merged_images[:30]
        base.description = best_desc
        base.in_stock = any_in_stock
        base.variants = design_variants
        collapsed.append(base)

    return collapsed, same_supplier_merged


EXCLUDED_CATEGORY_SLUGS = {"nightwear", "home-living", "other"}


def merge_products(
    raw_products: list[RawProduct],
    similarity_threshold: float = 0.76,
) -> tuple[list[UnifiedProduct], int]:
    """1) Filter banned categories, 2) Smart Name+Price variant grouping, 3) Cross-supplier deduplication."""
    allowed_raw = [
        p for p in raw_products
        if (p.unified_category_slug or "").strip().lower() not in EXCLUDED_CATEGORY_SLUGS
    ]
    collapsed, same_supplier_merged = _collapse_same_supplier_variants(allowed_raw)

    by_cat: dict[str, list[RawProduct]] = defaultdict(list)
    for p in collapsed:
        by_cat[p.unified_category_slug].append(p)

    unified: list[UnifiedProduct] = []
    cross_supplier_merged = 0

    for cat_slug, items in by_cat.items():
        clusters: list[list[RawProduct]] = []
        token_to_clusters: dict[str, list[int]] = defaultdict(list)

        for prod in items:
            p_tokens = set(_tokenize(prod.clean_name))
            placed = False

            if len(p_tokens) >= 2:
                cand_counts: dict[int, int] = defaultdict(int)
                for tok in p_tokens:
                    for c_idx in token_to_clusters.get(tok, ()):
                        cand_counts[c_idx] += 1

                for c_idx, overlap in sorted(cand_counts.items(), key=lambda kv: kv[1], reverse=True):
                    if overlap < 2:
                        break
                    cluster = clusters[c_idx]
                    if any(existing.supplier_id == prod.supplier_id for existing in cluster):
                        continue
                    rep = cluster[0]
                    if product_similarity(rep, prod) >= similarity_threshold:
                        cluster.append(prod)
                        placed = True
                        break

            if not placed:
                new_idx = len(clusters)
                clusters.append([prod])
                for tok in p_tokens:
                    token_to_clusters[tok].append(new_idx)

        for cluster in clusters:
            if len(cluster) > 1:
                cross_supplier_merged += len(cluster) - 1

            ranked = sorted(cluster, key=_offer_sort_key)
            winner = ranked[0]

            merged_images: list[str] = []
            best_desc = winner.description
            best_rating = winner.rating
            best_reviews = winner.review_count
            best_variants = winner.variants

            for item in ranked:
                for img in item.images:
                    if img and img not in merged_images:
                        merged_images.append(img)
                if len(item.description) > len(best_desc):
                    best_desc = item.description
                if item.rating > best_rating:
                    best_rating = item.rating
                if item.review_count > best_reviews:
                    best_reviews = item.review_count
                if len(item.variants) > len(best_variants):
                    best_variants = item.variants

            offers = [
                SupplierOffer(
                    supplier_id=o.supplier_id,
                    supplier_name=o.supplier_name,
                    supplier_product_id=o.supplier_product_id,
                    sku=o.sku,
                    product_url=o.product_url,
                    wholesale_price=o.wholesale_price,
                    retail_price=o.retail_price,
                    price_status=o.price_status,
                    in_stock=o.in_stock,
                    stock_qty=o.stock_qty,
                )
                for o in ranked
            ]

            uid_seed = f"{cat_slug}::{_norm_exact_key(winner.clean_name)}::{round(float(winner.wholesale_price))}::{round(float(winner.retail_price))}"
            unified_id = "PS-" + hashlib.sha1(uid_seed.encode("utf-8")).hexdigest()[:10].upper()

            unified.append(
                UnifiedProduct(
                    unified_id=unified_id,
                    name=winner.clean_name,
                    description=best_desc,
                    category=winner.unified_category,
                    category_slug=cat_slug,
                    winner_supplier_id=winner.supplier_id,
                    winner_supplier_name=winner.supplier_name,
                    winner_product_url=winner.product_url,
                    winner_sku=winner.sku or winner.supplier_product_id,
                    wholesale_price=winner.wholesale_price,
                    retail_price=winner.retail_price,
                    price_status=winner.price_status,
                    in_stock=winner.in_stock,
                    stock_qty=winner.stock_qty,
                    rating=best_rating,
                    review_count=best_reviews,
                    images=merged_images[:30],
                    variants=best_variants,
                    supplier_count=len(offers),
                    suppliers=offers,
                )
            )

    unified.sort(
        key=lambda u: (
            0 if u.in_stock else 1,
            0 if u.wholesale_price > 0 else 1,
            -u.supplier_count,
            u.name.lower(),
        )
    )
    return unified, same_supplier_merged + cross_supplier_merged
