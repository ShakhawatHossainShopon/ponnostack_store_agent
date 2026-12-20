"""ShopBase BD adapter (Authenticated Live In-Stock Portal Scraper + Public Fallback)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import re
from urllib.parse import urljoin
import httpx

from adapters.base import BaseSupplierAdapter
from core.category_merger import match_unified_category
from core.cleaner import clean_product_title, compute_retail_price
from core.config import DEFAULT_MARGIN_PERCENT, SHOPBASE_BD_PASSWORD, SHOPBASE_BD_PHONE
from core.models import RawProduct, SupplierCategory, SupplierFetchResult

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_CSRF_RE_1 = re.compile(r'name=["\']_token["\'][^>]*value=["\']([^"\']+)["\']', re.IGNORECASE)
_CSRF_RE_2 = re.compile(r'value=["\']([^"\']+)["\'][^>]*name=["\']_token["\']', re.IGNORECASE)
_CSRF_META_RE = re.compile(r'name=["\']csrf-token["\'][^>]*content=["\']([^"\']+)["\']', re.IGNORECASE)

_CAT_ID_RE = re.compile(r"/store/products/(\d+)/1")
_CAT_NAME_RE = re.compile(r'class=["\'][^"\']*category-name[^"\']*["\'][^>]*>(.*?)</p>', re.IGNORECASE | re.DOTALL)
_CAT_COUNT_RE = re.compile(r'product-cagetory-count-bages[^>]*>(.*?)</span>', re.IGNORECASE | re.DOTALL)

_DETAIL_PID_RE = re.compile(r"https?://shopbasebd\.com/store/products/details/(\d+)", re.IGNORECASE)
_PROD_NAME_RE = re.compile(r'class=["\'][^"\']*product-name[^"\']*["\'][^>]*>(.*?)</p>', re.IGNORECASE | re.DOTALL)
_PROD_PRICE_RE = re.compile(r'class=["\'][^"\']*price-td[^"\']*["\'][^>]*>(.*?)</td>', re.IGNORECASE | re.DOTALL)
_HD_DL_IMG_RE = re.compile(
    r'href=["\'](https?://shopbasebd\.com/public/uploads/shop/products/[^"\']*_L_[^"\']+)["\']',
    re.IGNORECASE,
)
_CARD_IMG_RE = re.compile(
    r'src=["\'](https?://shopbasebd\.com/public/uploads/shop/products/[^"\']+)["\']',
    re.IGNORECASE,
)


def parse_bn_number(text: str) -> float:
    cleaned = (text or "").translate(_BN_DIGITS)
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)", cleaned)
    if not m:
        return 0.0
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0


def create_authenticated_shopbase_client(
    timeout: float = 20.0,
    max_connections: int = 24,
) -> httpx.Client | None:
    """Create a logged-in httpx.Client for shopbasebd.com/store using .env credentials."""
    if not SHOPBASE_BD_PHONE or not SHOPBASE_BD_PASSWORD:
        return None

    limits = httpx.Limits(max_connections=max_connections, max_keepalive_connections=min(20, max_connections))
    client = httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        limits=limits,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        r_login = client.get("https://shopbasebd.com/store/login")
        if r_login.status_code != 200:
            client.close()
            return None
        tok_m = _CSRF_RE_1.search(r_login.text) or _CSRF_RE_2.search(r_login.text) or _CSRF_META_RE.search(r_login.text)
        token = tok_m.group(1) if tok_m else ""
        r_post = client.post(
            "https://shopbasebd.com/store/logincheck",
            data={
                "username": SHOPBASE_BD_PHONE,
                "password": SHOPBASE_BD_PASSWORD,
                "_token": token,
            },
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": "https://shopbasebd.com/store/login",
                "Accept": "application/json, text/javascript, */*; q=0.01",
            },
        )
        if r_post.status_code != 200:
            client.close()
            return None
        data = r_post.json()
        if data.get("result") != "success":
            client.close()
            return None
        return client
    except Exception:
        client.close()
        return None


class ShopBaseBDAdapter(BaseSupplierAdapter):
    supplier_id = "shopbase_bd"
    supplier_name = "ShopBase BD"
    fetch_mode = "SCRAPER"
    EXCLUDED_UNIFIED_SLUGS = {"nightwear", "home-living", "other"}
    # Explicitly excluded ShopBase BD categories:
    # 16: ইনার & নাইটি | 50,95,72,96,97,98,13,110,90: হোম/বেডশীট/ডাইনিং/কম্ফর্টার/কাথা/ব্লাঙ্কেট/হোম কেয়ার
    EXCLUDED_CATEGORY_IDS = {"16", "50", "95", "72", "96", "97", "98", "13", "110", "90"}

    def fetch_all(self, include_products: bool = True) -> SupplierFetchResult:
        # Prefer authenticated live-stock reseller portal when credentials are configured
        if SHOPBASE_BD_PHONE and SHOPBASE_BD_PASSWORD:
            return self._fetch_all_authenticated(include_products=include_products)
        return super().fetch_all(include_products=include_products)

    def _parse_auth_categories(self, raw_html: str) -> list[SupplierCategory]:
        parts = raw_html.split("category-column")
        seen_ids: set[str] = set()
        out: list[SupplierCategory] = []

        for chunk in parts[1:]:
            seg = chunk[:1600]
            m_id = _CAT_ID_RE.search(seg)
            if not m_id:
                continue
            cid = m_id.group(1).strip()
            if cid in seen_ids or cid in self.EXCLUDED_CATEGORY_IDS:
                continue

            m_nm = _CAT_NAME_RE.search(seg)
            clean_name = html.unescape(
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m_nm.group(1))).strip()
            ) if m_nm else ""
            if not clean_name:
                continue

            u_cat, u_slug = match_unified_category(clean_name)
            if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                continue

            m_ct = _CAT_COUNT_RE.search(seg)
            cnt = int(parse_bn_number(m_ct.group(1))) if m_ct else 0
            seen_ids.add(cid)

            out.append(
                SupplierCategory(
                    supplier_id=self.supplier_id,
                    supplier_name=self.supplier_name,
                    name=clean_name,
                    slug=cid,
                    url=f"https://shopbasebd.com/store/products/{cid}/1",
                    product_count=cnt,
                    unified_category=u_cat,
                    unified_category_slug=u_slug,
                )
            )
        return out

    def _parse_cards_from_page(self, page_html: str, cat: SupplierCategory) -> list[dict]:
        cards: list[dict] = []
        parts = page_html.split("product-column")
        for chunk in parts[1:]:
            seg = chunk[:2600]
            m_pid = _DETAIL_PID_RE.search(seg)
            if not m_pid:
                continue
            pid = m_pid.group(1).strip()

            m_nm = _PROD_NAME_RE.search(seg)
            raw_name = html.unescape(
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m_nm.group(1))).strip()
            ) if m_nm else ""
            if not raw_name:
                continue

            m_pr = _PROD_PRICE_RE.search(seg)
            wholesale = parse_bn_number(m_pr.group(1)) if m_pr else 0.0

            m_hd = _HD_DL_IMG_RE.search(seg)
            m_sm = _CARD_IMG_RE.search(seg)
            img_url = (m_hd.group(1) if m_hd else (m_sm.group(1) if m_sm else "")).strip()

            cards.append(
                {
                    "pid": pid,
                    "raw_name": raw_name,
                    "wholesale": wholesale,
                    "image": img_url,
                    "cat": cat,
                }
            )
        return cards

    def _fetch_auth_category_all_pages(self, client: httpx.Client, cat: SupplierCategory) -> list[dict]:
        if not cat.slug or not cat.slug.isdigit():
            return []
        if cat.product_count is not None and cat.product_count <= 0:
            return []

        cid = cat.slug
        base_cat_url = f"https://shopbasebd.com/store/products/{cid}"
        try:
            r1 = client.get(f"{base_cat_url}/1")
            if r1.status_code != 200 or "/store/login" in str(r1.url):
                return []
        except Exception:
            return []

        items = self._parse_cards_from_page(r1.text, cat)
        page_nums = [
            int(p)
            for p in re.findall(rf"https?://shopbasebd\.com/store/products/{cid}/(\d+)", r1.text)
        ]
        max_page = max(page_nums) if page_nums else 1
        max_page = min(max_page, 40)  # Safety cap

        for pg in range(2, max_page + 1):
            try:
                rp = client.get(f"{base_cat_url}/{pg}")
                if rp.status_code != 200 or "/store/login" in str(rp.url):
                    break
                page_cards = self._parse_cards_from_page(rp.text, cat)
                if not page_cards:
                    break
                items.extend(page_cards)
            except Exception:
                continue

        cat.product_count = len(items)
        return items

    def _fetch_all_authenticated(self, include_products: bool = True) -> SupplierFetchResult:
        client = create_authenticated_shopbase_client(timeout=22.0, max_connections=24)
        if client is None:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode="AUTH_SCRAPER",
                status="ERROR",
                source_url="https://shopbasebd.com/store/products/all",
                error="ShopBase BD login failed — check SHOPBASE_BD_PHONE / SHOPBASE_BD_PASSWORD in .env.",
            )

        try:
            r_all = client.get("https://shopbasebd.com/store/products/all")
            if r_all.status_code != 200 or "/store/login" in str(r_all.url):
                raise RuntimeError(f"Authenticated /store/products/all returned HTTP {r_all.status_code}")

            categories = self._parse_auth_categories(r_all.text)
            active_cats = [c for c in categories if (c.product_count or 0) > 0]

            products: list[RawProduct] = []
            if include_products and active_cats:
                seen_pids: set[str] = set()
                all_cards: list[dict] = []

                with ThreadPoolExecutor(max_workers=12) as pool:
                    futs = [pool.submit(self._fetch_auth_category_all_pages, client, cat) for cat in active_cats]
                    for fut in as_completed(futs):
                        all_cards.extend(fut.result())

                # Sort newest PID first so deduplication across categories keeps freshest listing
                all_cards.sort(key=lambda c: int(c["pid"]) if c["pid"].isdigit() else 0, reverse=True)

                for card in all_cards:
                    pid = card["pid"]
                    if pid in seen_pids:
                        continue
                    seen_pids.add(pid)

                    cat: SupplierCategory = card["cat"]
                    raw_name = card["raw_name"]
                    clean_name = clean_product_title(raw_name)
                    wholesale = float(card["wholesale"] or 0.0)
                    if wholesale <= 0:
                        continue

                    retail = compute_retail_price(
                        wholesale_price=wholesale,
                        supplier_retail_price=0.0,
                        margin_percent=DEFAULT_MARGIN_PERCENT,
                    )

                    u_cat, u_slug = match_unified_category(cat.name, clean_name)
                    if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                        continue

                    images = [card["image"]] if card["image"] else []
                    products.append(
                        RawProduct(
                            supplier_id=self.supplier_id,
                            supplier_name=self.supplier_name,
                            supplier_product_id=pid,
                            sku=f"SB-{pid}",
                            raw_name=raw_name,
                            clean_name=clean_name,
                            description=f"ShopBase BD — {cat.name}",
                            raw_category=cat.name,
                            unified_category=u_cat,
                            unified_category_slug=u_slug,
                            wholesale_price=round(wholesale, 2),
                            retail_price=round(retail, 2),
                            price_status="AVAILABLE",
                            in_stock=True,
                            images=images,
                            product_url=f"https://shopbasebd.com/store/products/details/{pid}",
                        )
                    )

            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode="AUTH_SCRAPER",
                status="OK",
                source_url="https://shopbasebd.com/store/products/all",
                categories_count=len(active_cats),
                products_count=len(products),
                categories=active_cats,
                products=products,
            )
        except Exception as exc:
            return SupplierFetchResult(
                supplier_id=self.supplier_id,
                supplier_name=self.supplier_name,
                fetch_mode="AUTH_SCRAPER",
                status="ERROR",
                source_url="https://shopbasebd.com/store/products/all",
                error=str(exc),
            )
        finally:
            client.close()

    # ---------- Public fallback (only used if credentials are not configured) ----------
    def parse_html_categories(self, raw_html: str, base_url: str) -> list[SupplierCategory]:
        links = re.findall(
            r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            raw_html,
            re.IGNORECASE | re.DOTALL,
        )
        seen_urls: set[str] = set()
        out: list[SupplierCategory] = []

        for href, txt in links:
            if "/store/sample/products/" not in href:
                continue
            full_url = urljoin(base_url, href.strip())
            if full_url in seen_urls:
                continue

            clean_name = html.unescape(
                re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt)).strip()
            )
            if not clean_name:
                continue

            _, u_slug = match_unified_category(clean_name)
            if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                continue

            seen_urls.add(full_url)
            slug = full_url.rstrip("/").rsplit("/", 1)[-1]
            out.append(
                SupplierCategory(
                    supplier_id=self.supplier_id,
                    supplier_name=self.supplier_name,
                    name=clean_name,
                    slug=slug,
                    url=full_url,
                )
            )
        return out

    def _fetch_category_products(
        self, client: httpx.Client, cat: SupplierCategory
    ) -> list[tuple[SupplierCategory, dict]]:
        if not cat.slug or not cat.slug.isdigit():
            return []
        url = f"https://shopbasebd.com/store/sample-product/data/{cat.slug}"
        try:
            resp = client.get(url)
            if resp.status_code != 200:
                return []
            data = resp.json()
            if not isinstance(data, list):
                return []
            cat.product_count = len(data)
            return [(cat, item) for item in data if isinstance(item, dict)]
        except Exception:
            return []

    def fetch_products_list(self, categories: list[SupplierCategory]) -> list[RawProduct]:
        seen_pids: set[str] = set()
        products: list[RawProduct] = []

        with httpx.Client(timeout=20.0, follow_redirects=True, headers=self.get_headers()) as client:
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(self._fetch_category_products, client, cat) for cat in categories]
                for fut in as_completed(futures):
                    for cat, item in fut.result():
                        pid = str(item.get("pid") or "").strip()
                        if not pid or pid in seen_pids:
                            continue
                        seen_pids.add(pid)

                        raw_name = html.unescape(str(item.get("name") or "")).strip()
                        if not raw_name:
                            continue
                        clean_name = clean_product_title(raw_name)

                        try:
                            wholesale = float(item.get("sprice") or 0)
                        except (TypeError, ValueError):
                            wholesale = 0.0
                        try:
                            suggested_retail = float(item.get("price") or 0)
                        except (TypeError, ValueError):
                            suggested_retail = 0.0

                        if suggested_retail > 0 and wholesale > suggested_retail * 2:
                            continue

                        retail = compute_retail_price(
                            wholesale_price=wholesale,
                            supplier_retail_price=suggested_retail,
                            margin_percent=DEFAULT_MARGIN_PERCENT,
                        )

                        u_cat, u_slug = match_unified_category(cat.name, clean_name)
                        if u_slug in self.EXCLUDED_UNIFIED_SLUGS:
                            continue

                        img_sm = str(item.get("img_sm") or "").strip()
                        images = (
                            [f"https://shopbasebd.com/public/uploads/shop/products/{img_sm}"]
                            if img_sm
                            else []
                        )

                        products.append(
                            RawProduct(
                                supplier_id=self.supplier_id,
                                supplier_name=self.supplier_name,
                                supplier_product_id=pid,
                                sku=f"SB-{pid}",
                                raw_name=raw_name,
                                clean_name=clean_name,
                                description=f"ShopBase BD — {cat.name}",
                                raw_category=cat.name,
                                unified_category=u_cat,
                                unified_category_slug=u_slug,
                                wholesale_price=round(wholesale, 2),
                                retail_price=round(retail, 2),
                                price_status="AVAILABLE" if wholesale > 0 else "LOGIN_REQUIRED",
                                in_stock=True,
                                images=images,
                                product_url=f"https://shopbasebd.com/store/products/details/{pid}",
                            )
                        )

        return products
