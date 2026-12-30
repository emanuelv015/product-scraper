import pytest

from product_scraper.url_utils import domain_slug, normalize_url, safe_slug, same_domain


def test_normalize_url_removes_tracking_and_fragments() -> None:
    url = normalize_url(
        "https://Example.COM/a/../produs/?utm_source=x&color=red&fbclid=1#details"
    )

    assert url == "https://example.com/produs/?color=red"


def test_same_domain_rejects_external_hosts() -> None:
    assert same_domain("https://shop.example/a", "https://shop.example/root")
    assert not same_domain("https://cdn.example/a", "https://shop.example/root")


def test_safe_slug_and_domain_slug() -> None:
    assert safe_slug("Carte Românească Premium!") == "carte-romaneasca-premium"
    assert domain_slug("https://www.example.ro/x") == "example.ro"


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://shop.example/item",
        "javascript:alert(1)",
        "https://user:password@shop.example/item",
        "https://../product",
        "https://shop.example:99999/product",
        "shop.example/products",
    ],
)
def test_rejects_unsafe_or_invalid_urls(url: str) -> None:
    with pytest.raises(ValueError):
        normalize_url(url)


def test_same_domain_includes_scheme_and_port() -> None:
    assert not same_domain("http://shop.example/item", "https://shop.example/")
    assert not same_domain("https://shop.example:8443/item", "https://shop.example/")
    assert same_domain("https://shop.example:443/item", "https://shop.example/")
