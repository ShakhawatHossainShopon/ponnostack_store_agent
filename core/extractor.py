"""Attribute and variant normalization + messy-title extraction."""

from __future__ import annotations

import re
from core.models import CanonicalProduct, CanonicalVariant

COLOR_ALIASES: dict[str, str] = {
    "blk": "Black",
    "black": "Black",
    "wht": "White",
    "white": "White",
    "nvy": "Navy",
    "navy": "Navy",
    "navy blue": "Navy",
    "blu": "Blue",
    "blue": "Blue",
    "red": "Red",
    "maroon": "Maroon",
    "grn": "Green",
    "green": "Green",
    "olive": "Olive",
    "gry": "Grey",
    "gray": "Grey",
    "grey": "Grey",
    "slv": "Silver",
    "silver": "Silver",
    "gold": "Gold",
    "pink": "Pink",
    "beige": "Beige",
    "khaki": "Khaki",
}

SIZE_ALIASES: dict[str, str] = {
    "small": "S",
    "s": "S",
    "medium": "M",
    "med": "M",
    "m": "M",
    "large": "L",
    "l": "L",
    "extra large": "XL",
    "xl": "XL",
    "xxl": "XXL",
    "2xl": "XXL",
    "3xl": "3XL",
    "xxxl": "3XL",
    "free size": "Free Size",
}

CATEGORY_ALIASES: dict[str, str] = {
    "mens shirt": "Shirts",
    "men shirt": "Shirts",
    "casual shirt": "Shirts",
    "formal shirt": "Shirts",
    "shirt": "Shirts",
    "shirts": "Shirts",
    "panjabi": "Panjabi",
    "mens panjabi": "Panjabi",
    "t-shirt": "T-Shirts",
    "tshirt": "T-Shirts",
    "polo": "Polo Shirts",
    "smartwatch": "Smartwatches",
    "smart watch": "Smartwatches",
    "watch": "Watches",
    "earbuds": "Audio & Earbuds",
    "tws": "Audio & Earbuds",
    "headphone": "Audio & Earbuds",
    "power bank": "Power Banks",
    "powerbank": "Power Banks",
    "gadget": "Gadgets",
    "bag": "Bags & Backpacks",
    "backpack": "Bags & Backpacks",
}


def normalize_option_key(key: str) -> str:
    """Normalize option key casing (e.g., colour -> Color, size -> Size)."""
    low = key.strip().lower()
    if low in {"color", "colour", "clr"}:
        return "Color"
    if low in {"size", "sz"}:
        return "Size"
    if low in {"storage", "rom", "capacity"}:
        return "Storage"
    if low in {"ram", "memory"}:
        return "RAM"
    if low in {"edition", "model", "version"}:
        return "Edition"
    return key.strip().title()


def normalize_option_value(key: str, value: str) -> str:
    """Normalize option values like Blk -> Black, Extra Large -> XL."""
    cleaned = " ".join(value.strip().split())
    low = cleaned.lower()
    if key == "Color" and low in COLOR_ALIASES:
        return COLOR_ALIASES[low]
    if key == "Size" and low in SIZE_ALIASES:
        return SIZE_ALIASES[low]
    return cleaned


def normalize_category(raw_category: str, title: str = "") -> str:
    """Map supplier-specific category names into unified storefront categories."""
    combined = f"{raw_category} {title}".lower()
    raw_low = raw_category.strip().lower()
    if raw_low in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[raw_low]
    for pattern, target in CATEGORY_ALIASES.items():
        if re.search(rf"\b{re.escape(pattern)}\b", combined):
            return target
    return raw_category.strip().title() or "General"


def extract_missing_variants_and_attrs(product: CanonicalProduct) -> CanonicalProduct:
    """Enrich messy supplier products by extracting Color/Size/Specs when missing."""
    text = f"{product.title} {product.description}"
    low = text.lower()

    # Normalize existing variant options
    normalized_variants: list[CanonicalVariant] = []
    for var in product.variants:
        norm_opts = {}
        for k, v in var.options.items():
            nk = normalize_option_key(k)
            norm_opts[nk] = normalize_option_value(nk, str(v))
        normalized_variants.append(
            CanonicalVariant(
                sku=var.sku,
                options=norm_opts,
                price=var.price,
                stock=var.stock,
                image=var.image,
            )
        )

    # If supplier gave no variants, infer Color / Size combinations from title/description
    if not normalized_variants and product.base_price > 0:
        found_colors = [
            canonical
            for alias, canonical in COLOR_ALIASES.items()
            if len(alias) > 2 and re.search(rf"\b{re.escape(alias)}\b", low)
        ]
        found_colors = list(dict.fromkeys(found_colors))

        found_sizes = []
        for token in re.findall(r"\b(S|M|L|XL|XXL|2XL|3XL|38|40|42|44)\b", text, flags=re.IGNORECASE):
            norm_sz = SIZE_ALIASES.get(token.lower(), token.upper())
            if norm_sz not in found_sizes:
                found_sizes.append(norm_sz)

        if found_colors or found_sizes:
            colors = found_colors or ["Standard"]
            sizes = found_sizes or []
            if sizes:
                per_stock = max(0, product.total_stock // max(1, len(colors) * len(sizes)))
                for c in colors:
                    for s in sizes:
                        opts = {"Size": s}
                        if c != "Standard":
                            opts["Color"] = c
                        normalized_variants.append(
                            CanonicalVariant(
                                sku=f"{product.supplier_product_id}-{c[:3].upper()}-{s}",
                                options=opts,
                                price=product.base_price,
                                stock=per_stock,
                                image=product.images[0] if product.images else None,
                            )
                        )
            else:
                per_stock = max(0, product.total_stock // max(1, len(colors)))
                for c in colors:
                    normalized_variants.append(
                        CanonicalVariant(
                            sku=f"{product.supplier_product_id}-{c[:3].upper()}",
                            options={"Color": c},
                            price=product.base_price,
                            stock=per_stock,
                            image=product.images[0] if product.images else None,
                        )
                    )

    # Extract useful spec attributes if missing
    attrs = dict(product.attributes)
    if "Fabric" not in attrs:
        for fabric in ("100% Cotton", "Cotton", "Linen", "Denim", "Polyester", "Fleece"):
            if fabric.lower() in low:
                attrs["Fabric"] = fabric
                break
    if "Warranty" not in attrs:
        m = re.search(r"(\d+\s*(?:months?|years?)\s*(?:official\s*)?warranty)", text, flags=re.IGNORECASE)
        if m:
            attrs["Warranty"] = m.group(1).strip().title()
    if "Battery" not in attrs:
        m = re.search(r"(\d{3,5}\s*mAh)", text, flags=re.IGNORECASE)
        if m:
            attrs["Battery"] = m.group(1).replace(" ", "")

    product.variants = normalized_variants
    product.attributes = attrs
    product.category = normalize_category(product.category, product.title)
    if product.variants and product.total_stock == 0:
        product.total_stock = sum(max(0, v.stock) for v in product.variants)
    return product
