"""ShopBase BD High-Resolution (_L_) Image, Real Description, Live Sizes & Stock Enricher.

When SHOPBASE_BD_PHONE / SHOPBASE_BD_PASSWORD are configured in .env, fetches the
authenticated /store/products/details/{pid} page to extract:
  - Verified live stock status (আছে vs নাই)
  - Exact available radio sizes (<input name="size" value="...">)
  - All full-resolution _L_ gallery images (excluding related products)
  - Clean product description from #descriptionCopy
  - Suggested max retail price (for supplier typo guard)
With permanent SQLite caching so subsequent rescans only fetch newly discovered PIDs.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import html
import json
import re
from typing import Any
import httpx

from adapters.shopbase_bd import create_authenticated_shopbase_client, parse_bn_number
from core.config import SHOPBASE_BD_PASSWORD, SHOPBASE_BD_PHONE
from core.database import get_conn
from core.models import UnifiedProduct

_SHOPBASE_IMG_RE = re.compile(
    r"^(https?://shopbasebd\.com/public/uploads/shop/products/)(\d+)_S_(\d+)\.[a-z0-9]+$",
    re.IGNORECASE,
)
_MAIN_IMG_RE = re.compile(
    r'<img[^>]+id=["\']mainProductImage["\'][^>]+src=["\']([^"\']+)["\']',
    re.IGNORECASE,
)
_MAIN_IMG_ALT_RE = re.compile(
    r'<img[^>]+src=["\']([^"\']+uploads/shop/products/[^"\']*_L_[^"\']+)["\']',
    re.IGNORECASE,
)
_ALL_L_IMGS_RE = re.compile(
    r"https?://shopbasebd\.com/public/uploads/shop/products/[A-Za-z0-9_.\-]*_L_[A-Za-z0-9_.\-]+",
    re.IGNORECASE,
)
_DESC_COPY_RE = re.compile(
    r'<div[^>]+id=["\']descriptionCopy["\'][^>]*>(.*?)</div>',
    re.IGNORECASE | re.DOTALL,
)
_DESC_P_RE = re.compile(
    r'<p[^>]+class=["\'][^"\']*text-muted[^"\']*["\'][^>]*>(.*?)</p>',
    re.IGNORECASE | re.DOTALL,
)
_RADIO_SIZE_RE = re.compile(
    r'<input[^>]*name=["\']size["\'][^>]*value=["\']([^"\']+)["\']|<input[^>]*value=["\']([^"\']+)["\'][^>]*name=["\']size["\']',
    re.IGNORECASE,
)
_STOCK_STATUS_RE = re.compile(r"স্টক:[^আন]{0,140}(আছে|নাই)", re.DOTALL)
_SUGGESTED_RETAIL_RE = re.compile(
    r"সাজেস্টেড বিক্রয় মূল্য সর্বোচ্চ\s*<span[^>]*>\s*([০-৯0-9,]+)\s*</span>",
    re.IGNORECASE | re.DOTALL,
)

_SIZE_LINE_RE = re.compile(
    r"(?:size|সাইজ)\s*[:\-–—=]*\s*([A-Za-z0-9 ,./&\-+]+)",
    re.IGNORECASE,
)
_STANDARD_SIZES = {"XS", "S", "M", "L", "XL", "XXL", "XXXL", "2XL", "3XL", "4XL", "FREE", "FREE SIZE"}


def _ensure_cache_tables() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS shopbase_hd_cache (
                pid TEXT PRIMARY KEY,
                hd_image TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                sizes_json TEXT NOT NULL DEFAULT '[]',
                gallery_json TEXT NOT NULL DEFAULT '[]',
                in_stock INTEGER NOT NULL DEFAULT 1,
                suggested_retail REAL NOT NULL DEFAULT 0,
                source_mode TEXT NOT NULL DEFAULT 'public',
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shopbase_img_hd_cache (
                sm_url TEXT PRIMARY KEY,
                hd_url TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )
        # Idempotent column upgrades for older local SQLite DBs
        existing_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(shopbase_hd_cache)").fetchall()
        }
        migrations = [
            ("gallery_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("in_stock", "INTEGER NOT NULL DEFAULT 1"),
            ("suggested_retail", "REAL NOT NULL DEFAULT 0"),
            ("source_mode", "TEXT NOT NULL DEFAULT 'public'"),
        ]
        for col, ddl in migrations:
            if col not in existing_cols:
                conn.execute(f"ALTER TABLE shopbase_hd_cache ADD COLUMN {col} {ddl}")


def _extract_sizes_from_desc(desc: str) -> list[str]:
    if not desc:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for m in _SIZE_LINE_RE.finditer(desc):
        raw = m.group(1).splitlines()[0]
        tokens = re.split(r"[,/|&]+|\s+", raw.strip())
        for tok in tokens:
            t = tok.strip(" .:-()").upper()
            if not t:
                continue
            if t in _STANDARD_SIZES or (t.isdigit() and 26 <= int(t) <= 52):
                if t not in seen:
                    seen.add(t)
                    found.append(t)
        if found:
            break
    return found


def _clean_html_desc(raw_html_block: str) -> str:
    txt = re.sub(r"<br\s*/?>", "\n", raw_html_block, flags=re.IGNORECASE)
    txt = re.sub(r"</p>", "\n", txt, flags=re.IGNORECASE)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in txt.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)[:2000]


def _fetch_pid_detail_auth(
    client: httpx.Client, pid: str
) -> tuple[str, str, list[str], str, list[str], int, float, str]:
    url = f"https://shopbasebd.com/store/products/details/{pid}"
    try:
        resp = client.get(url)
        if resp.status_code != 200 or not resp.text or "/store/login" in str(resp.url):
            return pid, "", [], "", [], 1, 0.0, "auth_err"
        page = resp.text

        # Cut off related-products grid below #copyButton so we don't mix related images
        cut_idx = page.find('id="copyButton"')
        main_section = page[:cut_idx] if cut_idx > 0 else page

        # All _L_ gallery images from the main product section
        gallery: list[str] = []
        seen_g: set[str] = set()
        for img_u in _ALL_L_IMGS_RE.findall(main_section):
            u = img_u.strip()
            if u and u not in seen_g:
                seen_g.add(u)
                gallery.append(u)
        hd_img = gallery[0] if gallery else ""

        # Live stock status (আছে = 1, নাই = 0)
        in_stock = 1
        m_st = _STOCK_STATUS_RE.search(main_section)
        if m_st:
            in_stock = 1 if m_st.group(1) == "আছে" else 0

        # Suggested max retail price
        suggested_retail = 0.0
        m_sr = _SUGGESTED_RETAIL_RE.search(main_section)
        if m_sr:
            suggested_retail = parse_bn_number(m_sr.group(1))

        # Exact clean description from #descriptionCopy
        desc = ""
        m_dc = _DESC_COPY_RE.search(page)
        if m_dc:
            desc = _clean_html_desc(m_dc.group(1))

        # Exact live available sizes from <input name="size" value="...">
        sizes: list[str] = []
        seen_sz: set[str] = set()
        for m_sz in _RADIO_SIZE_RE.finditer(main_section):
            val = html.unescape((m_sz.group(1) or m_sz.group(2) or "").strip())
            if val and val not in seen_sz:
                seen_sz.add(val)
                sizes.append(val)
        if not sizes:
            sizes = _extract_sizes_from_desc(desc)

        return pid, hd_img, gallery, desc, sizes, in_stock, suggested_retail, "auth"
    except Exception:
        return pid, "", [], "", [], 1, 0.0, "auth_err"


def _fetch_pid_detail_public(
    client: httpx.Client, pid: str
) -> tuple[str, str, list[str], str, list[str], int, float, str]:
    url = f"https://shopbasebd.com/store/sample/product/details/{pid}"
    try:
        resp = client.get(url)
        if resp.status_code != 200 or not resp.text:
            return pid, "", [], "", [], 1, 0.0, "public"
        page = resp.text

        hd_img = ""
        m = _MAIN_IMG_RE.search(page) or _MAIN_IMG_ALT_RE.search(page)
        if m:
            hd_img = m.group(1).strip()
        gallery = [hd_img] if hd_img else []

        desc = ""
        p_blocks = _DESC_P_RE.findall(page)
        candidates = [_clean_html_desc(b) for b in p_blocks]
        candidates = [c for c in candidates if c]
        if len(candidates) >= 2:
            desc = max(candidates[1:], key=len)
        elif len(candidates) == 1 and len(candidates[0]) > 35:
            desc = candidates[0]

        sizes = _extract_sizes_from_desc(desc)
        return pid, hd_img, gallery, desc, sizes, 1, 0.0, "public"
    except Exception:
        return pid, "", [], "", [], 1, 0.0, "public"


def _probe_hd_url(client: httpx.Client, sm_url: str, preferred_ext: str = "jpeg") -> tuple[str, str]:
    m = _SHOPBASE_IMG_RE.match(sm_url.strip())
    if not m:
        return sm_url, sm_url
    prefix, ts_str, idx = m.group(1), m.group(2), m.group(3)
    ts = int(ts_str)
    exts = [preferred_ext, "jpg" if preferred_ext == "jpeg" else "jpeg", "png", "webp"]
    candidates: list[str] = []
    for ext in exts[:2]:
        for delta in (0, 1, -1):
            candidates.append(f"{prefix}{ts + delta}_L_{idx}.{ext}")
    for ext in exts[2:]:
        candidates.append(f"{prefix}{ts}_L_{idx}.{ext}")

    for cand in candidates:
        try:
            r = client.head(cand)
            if r.status_code == 200:
                return sm_url, cand
        except Exception:
            continue
    return sm_url, sm_url


def enrich_shopbase_hd_details(
    unified_products: list[UnifiedProduct],
    max_variant_images_per_product: int = 50,
) -> dict[str, int]:
    """Upgrade ShopBase BD products in-place with verified HD (_L_) images, real descriptions, live sizes & stock."""
    _ensure_cache_tables()
    now_iso = datetime.now(timezone.utc).isoformat()

    sb_products = [p for p in unified_products if p.winner_supplier_id == "shopbase_bd"]
    if not sb_products:
        return {"shopbase_products": 0, "pids_fetched": 0, "images_upgraded": 0}

    use_auth = bool(SHOPBASE_BD_PHONE and SHOPBASE_BD_PASSWORD)

    # 1. Load existing caches from SQLite
    with get_conn() as conn:
        pid_cache: dict[str, dict[str, Any]] = {}
        for row in conn.execute(
            "SELECT pid, hd_image, description, sizes_json, gallery_json, in_stock, suggested_retail, source_mode FROM shopbase_hd_cache"
        ).fetchall():
            # If we now have authenticated mode, upgrade older public-mode cached PIDs automatically
            if use_auth and (row["source_mode"] or "public") != "auth":
                continue
            pid_cache[row["pid"]] = {
                "hd_image": row["hd_image"] or "",
                "gallery": json.loads(row["gallery_json"] or "[]"),
                "description": row["description"] or "",
                "sizes": json.loads(row["sizes_json"] or "[]"),
                "in_stock": int(row["in_stock"] if row["in_stock"] is not None else 1),
                "suggested_retail": float(row["suggested_retail"] or 0.0),
            }
        img_cache: dict[str, str] = {}
        for row in conn.execute("SELECT sm_url, hd_url FROM shopbase_img_hd_cache").fetchall():
            img_cache[row["sm_url"]] = row["hd_url"]

    # 2. Identify uncached main PIDs
    needed_pids: list[str] = []
    seen_pids: set[str] = set()
    for p in sb_products:
        m = re.match(r"^SB-(\d+)$", (p.winner_sku or "").strip())
        if m:
            pid = m.group(1)
            if pid not in pid_cache and pid not in seen_pids:
                seen_pids.add(pid)
                needed_pids.append(pid)

    # Fetch uncached main PIDs concurrently
    new_pid_rows: list[tuple[str, str, str, str, str, int, float, str, str]] = []
    if needed_pids:
        auth_client = create_authenticated_shopbase_client(timeout=15.0, max_connections=28) if use_auth else None
        if auth_client is not None:
            try:
                with ThreadPoolExecutor(max_workers=20) as pool:
                    futs = [pool.submit(_fetch_pid_detail_auth, auth_client, pid) for pid in needed_pids]
                    for fut in as_completed(futs):
                        pid, hd_img, gallery, desc, sizes, in_stk, sug_ret, mode = fut.result()
                        if mode == "auth":
                            pid_cache[pid] = {
                                "hd_image": hd_img,
                                "gallery": gallery,
                                "description": desc,
                                "sizes": sizes,
                                "in_stock": in_stk,
                                "suggested_retail": sug_ret,
                            }
                            new_pid_rows.append(
                                (
                                    pid,
                                    hd_img,
                                    desc,
                                    json.dumps(sizes, ensure_ascii=False),
                                    json.dumps(gallery, ensure_ascii=False),
                                    in_stk,
                                    sug_ret,
                                    mode,
                                    now_iso,
                                )
                            )
            finally:
                auth_client.close()
        else:
            limits = httpx.Limits(max_connections=30, max_keepalive_connections=24)
            with httpx.Client(
                timeout=12.0,
                follow_redirects=True,
                limits=limits,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            ) as client:
                with ThreadPoolExecutor(max_workers=24) as pool:
                    futs = [pool.submit(_fetch_pid_detail_public, client, pid) for pid in needed_pids]
                    for fut in as_completed(futs):
                        pid, hd_img, gallery, desc, sizes, in_stk, sug_ret, mode = fut.result()
                        pid_cache[pid] = {
                            "hd_image": hd_img,
                            "gallery": gallery,
                            "description": desc,
                            "sizes": sizes,
                            "in_stock": in_stk,
                            "suggested_retail": sug_ret,
                        }
                        new_pid_rows.append(
                            (
                                pid,
                                hd_img,
                                desc,
                                json.dumps(sizes, ensure_ascii=False),
                                json.dumps(gallery, ensure_ascii=False),
                                in_stk,
                                sug_ret,
                                mode,
                                now_iso,
                            )
                        )

        if new_pid_rows:
            with get_conn() as conn:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO shopbase_hd_cache
                    (pid, hd_image, description, sizes_json, gallery_json, in_stock, suggested_retail, source_mode, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    new_pid_rows,
                )

    # 3. Collect any remaining _S_ image URLs (nearly 0 in auth mode because cards already carry _L_!)
    needed_sm_urls: list[tuple[str, str]] = []
    seen_sm: set[str] = set()
    for p in sb_products:
        m = re.match(r"^SB-(\d+)$", (p.winner_sku or "").strip())
        main_hd = pid_cache.get(m.group(1), {}).get("hd_image", "") if m else ""
        pref_ext = "jpg" if main_hd.lower().endswith(".jpg") else "jpeg"

        if main_hd and p.images and _SHOPBASE_IMG_RE.match(p.images[0]):
            img_cache[p.images[0]] = main_hd

        for img_url in p.images[:max_variant_images_per_product]:
            if _SHOPBASE_IMG_RE.match(img_url) and img_url not in img_cache and img_url not in seen_sm:
                seen_sm.add(img_url)
                needed_sm_urls.append((img_url, pref_ext))

        v_checked = 0
        for v in p.variants:
            if isinstance(v, dict) and v.get("type") == "design_variant":
                v_img = str(v.get("image") or "").strip()
                if _SHOPBASE_IMG_RE.match(v_img) and v_img not in img_cache and v_img not in seen_sm:
                    seen_sm.add(v_img)
                    needed_sm_urls.append((v_img, pref_ext))
                v_checked += 1
                if v_checked >= max_variant_images_per_product:
                    break

    new_img_rows: list[tuple[str, str, str]] = []
    if needed_sm_urls:
        limits = httpx.Limits(max_connections=40, max_keepalive_connections=32)
        with httpx.Client(
            timeout=8.0,
            follow_redirects=True,
            limits=limits,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as client:
            with ThreadPoolExecutor(max_workers=32) as pool:
                futs = [pool.submit(_probe_hd_url, client, u, ext) for u, ext in needed_sm_urls]
                for fut in as_completed(futs):
                    sm_u, hd_u = fut.result()
                    img_cache[sm_u] = hd_u
                    new_img_rows.append((sm_u, hd_u, now_iso))

        with get_conn() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO shopbase_img_hd_cache (sm_url, hd_url, updated_at) VALUES (?, ?, ?)",
                new_img_rows,
            )

    # 4. Apply HD images, gallery, descriptions, sizes, and live stock/typo verification in-place
    upgraded_images_count = 0
    oos_caught = 0
    typo_caught = 0
    for p in sb_products:
        m = re.match(r"^SB-(\d+)$", (p.winner_sku or "").strip())
        info = pid_cache.get(m.group(1), {}) if m else {}
        main_hd = info.get("hd_image", "")
        gallery = info.get("gallery") or ([] if not main_hd else [main_hd])

        # Live stock double-check from authenticated detail page
        if info and info.get("in_stock", 1) == 0:
            p.in_stock = False
            oos_caught += 1

        # Supplier wholesale price typo guard (e.g. wholesale 12,870 vs suggested retail 1,750)
        sug_ret = float(info.get("suggested_retail") or 0.0)
        if sug_ret > 0 and p.wholesale_price > sug_ret * 2:
            p.in_stock = False
            typo_caught += 1

        new_images: list[str] = []
        seen_imgs: set[str] = set()
        for g_img in gallery:
            if g_img and g_img not in seen_imgs:
                seen_imgs.add(g_img)
                new_images.append(g_img)
                upgraded_images_count += 1

        for u in p.images:
            mapped = img_cache.get(u, u)
            if mapped and mapped not in seen_imgs:
                seen_imgs.add(mapped)
                new_images.append(mapped)
                if mapped != u:
                    upgraded_images_count += 1
        if new_images:
            p.images = new_images[:30]

        for v in p.variants:
            if isinstance(v, dict) and v.get("type") == "design_variant":
                v_img = str(v.get("image") or "").strip()
                if v_img in img_cache:
                    v["image"] = img_cache[v_img]

        real_desc = info.get("description", "")
        if real_desc and (not p.description or p.description.startswith("ShopBase BD —")):
            p.description = real_desc

        sizes = info.get("sizes") or []
        if sizes:
            has_size_attr = any(
                isinstance(v, dict) and str(v.get("attribute") or "").lower() == "size"
                for v in p.variants
            )
            if not has_size_attr:
                p.variants.append({"attribute": "Size", "options": sizes})

    return {
        "shopbase_products": len(sb_products),
        "pids_fetched": len(needed_pids),
        "variant_imgs_probed": len(needed_sm_urls),
        "images_upgraded": upgraded_images_count,
        "oos_caught": oos_caught,
        "typo_caught": typo_caught,
        "auth_mode": 1 if use_auth else 0,
    }
