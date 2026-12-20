"""Unified Bangla + English category matcher and deduplicator across suppliers."""

from __future__ import annotations

import re

# Ordered rules: (unified_name, slug, keywords)
CATEGORY_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "Kids & Baby",
        "kids-baby",
        (
            "kids", "kid", "baby", "বেবি", "কিডস", "বয়েজ", "গার্লস", "পরী ড্রেস", "খেলনা", "দোলনা",
        ),
    ),
    (
        "Nightwear & Loungewear",
        "nightwear",
        (
            "nightwear", "pj set", "নাইটি", "ইনার",
        ),
    ),
    (
        "T-Shirts & Polos",
        "t-shirts-polos",
        (
            "t-shirt", "tshirt", "polo", "raglan", "টিশার্ট", "টি-শার্ট", "পলো",
            "ড্রপসোল্ডার", "ফুল স্লিভ সেট", "হাফ স্লিভ সেট", "ওয়ার্ল্ড কাপ", "জার্সি", "jersey",
        ),
    ),
    (
        "Hoodies, Jackets & Winter",
        "hoodies-jackets",
        (
            "hoodie", "jacket", "sweater", "sweatshirt", "winter", "overcoat", "shawl", "raincoat",
            "হুডি", "জ্যাকেট", "সুয়েটার", "সুইটশার্ট", "সুয়েটশার্ট", "ওভারকোট", "শাল", "রেইন কোট",
        ),
    ),
    (
        "Shirts",
        "shirts",
        (
            "shirt", "shacket", "শার্ট", "শ্যাকেট",
        ),
    ),
    (
        "Pants & Trousers",
        "pants-trousers",
        (
            "pant", "trouser", "jogger", "jeans", "প্যান্ট", "ট্রাউজার", "জগারস", "শর্ট কম্বো",
        ),
    ),
    (
        "Panjabi & Islamic Wear",
        "panjabi-islamic",
        (
            "panjabi", "punjabi", "islamic", "পাঞ্জাবি", "কাতুয়া", "সুন্নাতি",
        ),
    ),
    (
        "Women's Fashion",
        "womens-fashion",
        (
            "women", "borka", "abaya", "hijab", "khimar", "salwar", "kameez", "3 pcs", "three piece",
            "থ্রিপিস", "থ্রীপিস", "শাড়ি", "শাড়ী", "বোরকা", "হিজাব", "নিকাব", "গাউন", "কুর্তি",
            "ওয়েস্টার্ন", "লেহেঙ্গা", "স্কার্ট",
        ),
    ),
    (
        "Bags & Backpacks",
        "bags-backpacks",
        (
            "bag", "backpack", "purse", "ব্যাগ", "পার্স",
        ),
    ),
    (
        "Watches & Smartwatches",
        "watches",
        (
            "watch", "ঘড়ি", "স্মার্ট-ওয়াচ", "ওয়াচ",
        ),
    ),
    (
        "Earbuds, Headphones & Speakers",
        "audio",
        (
            "earbud", "headphone", "speaker", "bluetooth", "tws", "airpods", "হেডফোন", "স্পিকার",
        ),
    ),
    (
        "Power Banks, Chargers & Cables",
        "power-chargers",
        (
            "power bank", "power-bank", "charger", "cable", "adapter", "converter", "পাওয়ার-ব্যাংক",
        ),
    ),
    (
        "Electronics, Gadgets & Cameras",
        "electronics-gadgets",
        (
            "camera", "ক্যামেরা", "computer", "mouse", "key-board", "keyboard", "gaming",
            "content tools", "electronic", "gadget", "গ্যাজেটস", "light", "fan", "ফ্যান",
            "mobile accessories",
        ),
    ),
    (
        "Home, Bedding & Kitchen",
        "home-living",
        (
            "bed sheet", "bedsheet", "table cloth", "kitchen", "dining", "home", "blanket",
            "বেডশিট", "বেডশীট", "ডাইনিং", "এসি কাথা", "কম্ফর্টার", "ব্লাঙ্কেট", "গৃহ সজ্জা",
            "হোম কেয়ার", "ছাতা",
        ),
    ),
    (
        "Health, Beauty & Accessories",
        "health-beauty-accessories",
        (
            "health", "beauty", "shaver", "trimmer", "jewellery", "jewelry", "accessories",
            "বিউটি", "পার্সোনাল কেয়ার", "ন্যাচারাল কেয়ার", "এক্সেসরিজ", "ক্লিপ", "ব্যান্ড",
        ),
    ),
    (
        "Sports, Bikes & Gifts",
        "sports-gifts",
        (
            "sport", "bike", "combo", "gift", "mystery", "স্পোর্টস", "গিফট", "মিস্ট্রি", "টয়স",
        ),
    ),
]


def match_unified_category(raw_category: str, product_title: str = "") -> tuple[str, str]:
    """Match a supplier's raw Bangla/English category (plus title fallback) to a unified category."""
    cat_norm = re.sub(r"\s+", " ", (raw_category or "").lower()).strip()
    title_norm = re.sub(r"\s+", " ", (product_title or "").lower()).strip()

    # Pass 1: match against raw_category directly (highest accuracy)
    if cat_norm:
        for unified_name, slug, keywords in CATEGORY_RULES:
            if any(kw in cat_norm for kw in keywords):
                return unified_name, slug

    # Pass 2: fallback to product_title if raw_category was generic/empty (e.g. "Men's Fashion")
    if title_norm:
        for unified_name, slug, keywords in CATEGORY_RULES:
            if any(kw in title_norm for kw in keywords):
                return unified_name, slug

    return "Other", "other"
