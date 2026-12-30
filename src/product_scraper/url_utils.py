from __future__ import annotations

import hashlib
import ipaddress
import posixpath
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from slugify import slugify

TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "gbraid",
    "wbraid",
    "mc_cid",
    "mc_eid",
    "ref",
    "ref_src",
    "source",
}


def normalize_url(url: str, base_url: str | None = None) -> str:
    absolute = urljoin(base_url, url) if base_url else url
    parsed = urlparse(absolute)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("A valid absolute HTTP or HTTPS URL is required.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are not supported.")
    if any(ch.isspace() or ch == "\\" for ch in parsed.netloc):
        raise ValueError("Invalid URL host.")
    host = parsed.hostname
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if (
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host, re.I)
            or ".." in host
        ):
            raise ValueError("Invalid URL host.")
    port = parsed.port
    netloc = parsed.netloc.lower()
    if (scheme, port) in {("http", 80), ("https", 443)}:
        netloc = netloc.rsplit(":", 1)[0]
    path = posixpath.normpath(parsed.path or "/")
    if parsed.path.endswith("/") and not path.endswith("/"):
        path += "/"
    if path == ".":
        path = "/"

    clean_query = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=False):
        lowered = key.lower()
        if lowered in TRACKING_QUERY_KEYS or lowered.startswith(
            TRACKING_QUERY_PREFIXES
        ):
            continue
        clean_query.append((key, value))

    return urlunparse(
        (scheme, netloc, path, "", urlencode(clean_query, doseq=True), "")
    )


def same_domain(url: str, root_url: str) -> bool:
    try:
        left, right = urlparse(normalize_url(url)), urlparse(normalize_url(root_url))
        return (left.scheme, left.netloc) == (right.scheme, right.netloc)
    except ValueError:
        return False


def domain_slug(url: str) -> str:
    parsed = urlparse(normalize_url(url))
    host = parsed.hostname or "site"
    host = host.replace(":", "-")
    host = (
        host.removeprefix("www.")
        if parsed.scheme == "https" and host.startswith("www.")
        else host
    )
    return f"{host}-{parsed.port}" if parsed.port else host


def path_category_slug(url: str) -> str:
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) <= 1:
        return "uncategorized"
    candidate = parts[-2] if looks_like_product_url(url) else parts[-1]
    return safe_slug(candidate) or "uncategorized"


def safe_slug(value: str, fallback: str = "item") -> str:
    clean = slugify(value, lowercase=True, max_length=90)
    if clean:
        return clean
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]
    return f"{fallback}-{digest}"


def product_id(domain: str, source_url: str, title: str) -> str:
    digest = hashlib.sha1(f"{domain}|{source_url}|{title}".encode("utf-8")).hexdigest()[
        :16
    ]
    return f"{safe_slug(title, 'product')}-{digest}"


def looks_like_product_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    product_markers = (
        "/product",
        "/produs",
        "/p/",
        "/dp/",
        "/item",
        "/shop/",
        "/catalog/",
    )
    return any(marker in path for marker in product_markers) or path.count("/") >= 3
