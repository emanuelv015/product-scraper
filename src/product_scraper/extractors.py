from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Iterable
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from product_scraper.models import ProductCandidate
from product_scraper.url_utils import normalize_url, path_category_slug, same_domain

PRICE_RE = re.compile(
    r"(?P<prefix>lei|ron|eur|€|\$|usd)?\s*(?P<price>\d+(?:[.,]\d{2})?)\s*(?P<suffix>lei|ron|eur|€|\$|usd)?",
    re.I,
)
PRODUCT_LINK_RE = re.compile(r"(produs|product|/p/|/dp/|item|shop|catalog)", re.I)
CATEGORY_LINK_RE = re.compile(r"(categorie|category|catalog|shop|page=|pagin)", re.I)
DENY_PATH_RE = re.compile(
    r"(blog|news|article|login|account|cart|checkout|privacy|terms|anpc|contact|about|politic)",
    re.I,
)


def extract_products(html: str, page_url: str) -> list[ProductCandidate]:
    soup = BeautifulSoup(html, "html.parser")
    candidates: list[ProductCandidate] = []
    candidates.extend(extract_json_ld_products(soup, page_url))
    candidates.extend(extract_next_data_products(soup, page_url))
    candidates.extend(extract_dom_products(soup, page_url))
    if not candidates:
        candidates.extend(extract_page_product(soup, page_url))
    return dedupe_candidates(candidates)


def discover_links(html: str, page_url: str, root_url: str) -> list[str]:
    soup = BeautifulSoup(html, "html.parser")
    links: list[str] = []
    for anchor in soup.select("a[href]"):
        href = anchor.get("href")
        if not href or href.startswith(("mailto:", "tel:", "javascript:")):
            continue
        try:
            normalized = normalize_url(href, page_url)
        except ValueError:
            continue
        if not same_domain(normalized, root_url):
            continue
        path = urlparse(normalized).path
        if DENY_PATH_RE.search(path):
            continue
        text = clean_text(anchor.get_text(" "))
        rel = (
            " ".join(anchor.get("rel", []))
            if isinstance(anchor.get("rel"), list)
            else ""
        )
        if (
            PRODUCT_LINK_RE.search(normalized)
            or CATEGORY_LINK_RE.search(normalized)
            or "next" in text.lower()
            or "urm" in text.lower()
            or "next" in rel.lower()
        ):
            links.append(normalized)
    return list(dict.fromkeys(links))


def extract_json_ld_products(
    soup: BeautifulSoup, page_url: str
) -> list[ProductCandidate]:
    found: list[ProductCandidate] = []
    for script in soup.select('script[type="application/ld+json"]'):
        raw = script.string or script.get_text()
        for node in parse_json_fragments(raw):
            for product in find_product_nodes(node):
                candidate = candidate_from_mapping(product, page_url, "json-ld", 0.92)
                if candidate:
                    found.append(candidate)
    return found


def extract_next_data_products(
    soup: BeautifulSoup, page_url: str
) -> list[ProductCandidate]:
    script = soup.select_one("script#__NEXT_DATA__")
    if not script:
        return []
    raw = script.string or script.get_text()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []

    candidates: list[ProductCandidate] = []
    for node in walk(data):
        if not isinstance(node, dict):
            continue
        if not looks_like_product_mapping(node):
            continue
        candidate = candidate_from_mapping(node, page_url, "next-data", 0.76)
        if candidate:
            candidates.append(candidate)
    return candidates


def extract_dom_products(soup: BeautifulSoup, page_url: str) -> list[ProductCandidate]:
    candidates: list[ProductCandidate] = []
    selectors = [
        "[itemtype*='Product']",
        "[data-product-id]",
        "[data-sku]",
        ".product",
        ".product-card",
        ".product-item",
        ".card",
        "article",
    ]
    seen_ids: set[int] = set()
    for selector in selectors:
        for node in soup.select(selector):
            if id(node) in seen_ids or not isinstance(node, Tag):
                continue
            seen_ids.add(id(node))
            candidate = candidate_from_dom_node(node, page_url)
            if candidate:
                candidates.append(candidate)
    return candidates


def extract_page_product(soup: BeautifulSoup, page_url: str) -> list[ProductCandidate]:
    title = first_text(
        soup,
        [
            "h1[itemprop='name']",
            "h1.product-title",
            "h1",
            "meta[property='og:title']",
        ],
    )
    if not title:
        return []
    image_urls = extract_images_from_node(soup, page_url, limit=8)
    price, currency = extract_node_price(soup)
    description = meta_content(soup, "description") or first_text(
        soup,
        ["[itemprop='description']", ".description", ".product-description"],
    )
    signals = sum(bool(value) for value in [title, image_urls, price, description])
    if (
        signals < 3
        or not price
        or not soup.select_one("[itemprop=price], .product-price, .price")
    ):
        return []
    confidence = 0.62 + min(signals, 4) * 0.07
    return [
        ProductCandidate(
            source_url=page_url,
            canonical_url=canonical_url(soup, page_url),
            category=path_category_slug(page_url),
            breadcrumbs=extract_breadcrumbs(soup),
            title=title,
            brand=first_text(soup, ["[itemprop='brand']", ".brand"]),
            sku=first_text(soup, ["[itemprop='sku']", ".sku"]),
            price=price,
            currency=currency,
            availability=first_text(
                soup, ["[itemprop='availability']", ".availability"]
            ),
            description=description,
            short_description=shorten(description),
            image_urls=image_urls,
            image_alts=extract_image_alts(soup, page_url),
            confidence=min(confidence, 0.88),
            method="page-heuristic",
            warnings=[] if confidence >= 0.7 else ["low-confidence-page-product"],
        )
    ]


def candidate_from_mapping(
    data: dict[str, Any],
    page_url: str,
    method: str,
    confidence: float,
) -> ProductCandidate | None:
    title = string_value(data.get("name") or data.get("title"))
    if not title:
        return None
    offers = first_mapping(data.get("offers"))
    price = string_value(
        data.get("price") if data.get("price") is not None else offers.get("price")
    )
    currency = string_value(data.get("priceCurrency") or offers.get("priceCurrency"))
    images = normalize_images(data.get("image") or data.get("images"), page_url)
    description = string_value(data.get("description"))
    brand = data.get("brand")
    brand_name = string_value(brand.get("name") if isinstance(brand, dict) else brand)
    sku = string_value(data.get("sku") or data.get("mpn") or data.get("productID"))
    availability = string_value(data.get("availability") or offers.get("availability"))
    signals = sum(bool(value) for value in [title, images, price, sku, description])
    if signals < 2:
        return None
    adjusted = min(confidence, 0.55 + signals * 0.1)
    canonical = optional_url(string_value(data.get("url")), page_url)
    source_url = canonical or page_url
    return ProductCandidate(
        source_url=source_url,
        canonical_url=canonical,
        category=path_category_slug(page_url),
        breadcrumbs=[],
        title=title,
        brand=brand_name,
        sku=sku,
        price=price,
        currency=currency,
        availability=availability,
        description=description,
        short_description=shorten(description),
        image_urls=images,
        attributes=extract_attributes(data),
        confidence=adjusted,
        method=method,
        warnings=[] if adjusted >= 0.7 else ["low-confidence-structured-product"],
    )


def candidate_from_dom_node(node: Tag, page_url: str) -> ProductCandidate | None:
    title = first_text_in_node(
        node,
        [
            "[itemprop='name']",
            ".product-title",
            ".product-name",
            ".title",
            "h1",
            "h2",
            "h3",
            "a[title]",
        ],
    )
    if not title:
        title_attr = node.select_one("a[title]")
        title = clean_text(title_attr.get("title", "")) if title_attr else ""
    images = extract_images_from_node(node, page_url, limit=4)
    price, currency = extract_node_price(node)
    href = node.select_one("a[href]")
    source_url = optional_url(href.get("href"), page_url) if href else page_url
    if not source_url:
        return None
    description = first_text_in_node(node, [".description", ".excerpt", "p"])
    sku = node.get("data-sku") or node.get("data-product-id")
    signals = sum(bool(value) for value in [title, images, price, sku])
    if signals < 3 or not title or not price:
        return None
    confidence = min(0.82, 0.48 + signals * 0.11)
    return ProductCandidate(
        source_url=source_url,
        category=path_category_slug(page_url),
        title=title,
        sku=string_value(sku),
        price=price,
        currency=currency,
        description=description,
        short_description=shorten(description),
        image_urls=images,
        image_alts=extract_image_alts(node, page_url),
        confidence=confidence,
        method="dom-card",
        warnings=[] if confidence >= 0.7 else ["low-confidence-dom-card"],
    )


def dedupe_candidates(candidates: Iterable[ProductCandidate]) -> list[ProductCandidate]:
    by_key: dict[str, ProductCandidate] = {}
    for candidate in candidates:
        key = (
            candidate.canonical_url
            or f"{candidate.source_url}|{candidate.title.lower()}"
        )
        previous = by_key.get(key)
        if not previous or candidate.confidence > previous.confidence:
            by_key[key] = candidate
    return list(by_key.values())


def parse_json_fragments(raw: str) -> list[Any]:
    if not raw.strip():
        return []
    try:
        return [json.loads(raw)]
    except json.JSONDecodeError:
        pass
    fragments = []
    for match in re.finditer(r"\{.*?\}", raw, flags=re.S):
        try:
            fragments.append(json.loads(match.group(0)))
        except json.JSONDecodeError:
            continue
    return fragments


def find_product_nodes(node: Any) -> Iterable[dict[str, Any]]:
    if isinstance(node, list):
        for item in node:
            yield from find_product_nodes(item)
    elif isinstance(node, dict):
        node_type = node.get("@type") or node.get("type")
        if isinstance(node_type, list):
            is_product = any(str(item).lower() == "product" for item in node_type)
        else:
            is_product = str(node_type).lower() == "product"
        if is_product:
            yield node
        for value in node.values():
            yield from find_product_nodes(value)


def walk(node: Any) -> Iterable[Any]:
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def looks_like_product_mapping(node: dict[str, Any]) -> bool:
    keys = Counter(key.lower() for key in node.keys())
    return bool(keys["name"] or keys["title"]) and bool(
        keys["price"]
        or keys["offers"]
        or keys["sku"]
        or keys["image"]
        or keys["images"]
    )


def first_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                return item
    return {}


def normalize_images(value: Any, page_url: str) -> list[str]:
    if isinstance(value, str):
        normalized = optional_url(value, page_url)
        return [normalized] if normalized else []
    if isinstance(value, dict):
        url = value.get("url") or value.get("contentUrl")
        return normalize_images(url, page_url) if isinstance(url, str) else []
    if isinstance(value, list):
        images: list[str] = []
        for item in value:
            images.extend(normalize_images(item, page_url))
        return list(dict.fromkeys(images))
    return []


def extract_images_from_node(
    node: Tag | BeautifulSoup, page_url: str, limit: int
) -> list[str]:
    images: list[str] = []
    for img in node.select(
        "img[src], img[data-src], img[data-lazy-src], source[srcset]"
    ):
        raw = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("srcset")
        )
        if not raw:
            continue
        src = str(raw).split(",")[0].split()[0]
        if src.startswith("data:"):
            continue
        normalized = optional_url(src, page_url)
        if normalized:
            images.append(normalized)
        if len(images) >= limit:
            break
    og_image = meta_content(node, "og:image", property_name=True)
    if og_image:
        normalized = optional_url(og_image, page_url)
        if normalized:
            images.append(normalized)
    return list(dict.fromkeys(images))


def extract_image_alts(node: Tag | BeautifulSoup, page_url: str) -> dict[str, str]:
    alts: dict[str, str] = {}
    for img in node.select("img[src], img[data-src], img[data-lazy-src]"):
        raw = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        alt = clean_text(img.get("alt", ""))
        if raw and alt:
            normalized = optional_url(str(raw), page_url)
            if normalized:
                alts[normalized] = alt
    return alts


def extract_breadcrumbs(soup: BeautifulSoup) -> list[str]:
    selectors = [
        "[itemtype*='BreadcrumbList'] [itemprop='name']",
        ".breadcrumb a",
        ".breadcrumbs a",
        "nav[aria-label*='breadcrumb' i] a",
    ]
    items: list[str] = []
    for selector in selectors:
        items = [clean_text(item.get_text(" ")) for item in soup.select(selector)]
        items = [item for item in items if item]
        if items:
            return items
    return []


def extract_price_from_text(text: str) -> tuple[str | None, str | None]:
    match = next(
        (
            m
            for m in PRICE_RE.finditer(text.replace("\xa0", " "))
            if m.group("prefix") or m.group("suffix")
        ),
        None,
    )
    if not match:
        return None, None
    price = match.group("price").replace(",", ".")
    raw_currency = (match.group("prefix") or match.group("suffix") or "").upper()
    currency = {"LEI": "RON", "€": "EUR", "$": "USD"}.get(
        raw_currency, raw_currency or None
    )
    return price, currency


def extract_node_price(node: Tag | BeautifulSoup) -> tuple[str | None, str | None]:
    price_node = node.select_one("[itemprop=price], .product-price, .price")
    if price_node:
        text = str(price_node.get("content") or price_node.get_text(" ", strip=True))
        price, currency = extract_price_from_text(text)
        if price is not None:
            return price, currency
        if re.fullmatch(r"\d+(?:[.,]\d{1,2})?", text.strip()):
            currency_node = node.select_one("[itemprop=priceCurrency]")
            currency = (
                str(currency_node.get("content") or currency_node.get_text(strip=True))
                if currency_node
                else None
            )
            return text.strip().replace(",", "."), currency
    return extract_price_from_text(node.get_text(" ", strip=True))


def optional_url(value: str | None, page_url: str) -> str | None:
    if not value:
        return None
    try:
        return normalize_url(value, page_url)
    except ValueError:
        return None


def extract_attributes(data: dict[str, Any]) -> dict[str, Any]:
    ignored = {
        "@context",
        "@type",
        "name",
        "title",
        "description",
        "image",
        "images",
        "offers",
        "brand",
        "sku",
        "mpn",
        "productID",
        "url",
    }
    return {
        key: value
        for key, value in data.items()
        if key not in ignored and scalarish(value)
    }


def scalarish(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def first_text(soup: BeautifulSoup, selectors: list[str]) -> str | None:
    for selector in selectors:
        if selector.startswith("meta"):
            content = meta_content(soup, "og:title", property_name=True)
            if content:
                return clean_text(content)
        node = soup.select_one(selector)
        if node:
            text = clean_text(node.get_text(" "))
            if text:
                return text
    return None


def first_text_in_node(node: Tag, selectors: list[str]) -> str | None:
    for selector in selectors:
        found = node.select_one(selector)
        if found:
            text = clean_text(found.get_text(" "))
            if text:
                return text
    return None


def meta_content(
    soup: Tag | BeautifulSoup, name: str, property_name: bool = False
) -> str | None:
    attr = "property" if property_name else "name"
    node = soup.select_one(f"meta[{attr}='{name}']")
    if not node and not property_name:
        node = soup.select_one(f"meta[property='{name}']")
    content = node.get("content") if node else None
    return clean_text(str(content)) if content else None


def canonical_url(soup: BeautifulSoup, page_url: str) -> str | None:
    link = soup.select_one("link[rel='canonical'][href]")
    if not link:
        return None
    return optional_url(str(link.get("href")), page_url)


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def string_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (str, int, float)):
        text = clean_text(str(value))
        return text or None
    return None


def shorten(value: str | None, length: int = 220) -> str | None:
    if not value:
        return None
    text = clean_text(value)
    if len(text) <= length:
        return text
    return text[: length - 1].rsplit(" ", 1)[0] + "…"
