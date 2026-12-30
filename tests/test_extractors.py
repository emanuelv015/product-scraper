from pathlib import Path

from product_scraper.extractors import discover_links, extract_products

FIXTURES = Path(__file__).parent / "fixtures"


def read_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_extracts_json_ld_product() -> None:
    products = extract_products(
        read_fixture("product_jsonld.html"),
        "https://shop.example/products/book-one",
    )

    assert len(products) == 1
    product = products[0]
    assert product.title == "Book One"
    assert product.sku == "BOOK-001"
    assert product.brand == "Example Press"
    assert product.price == "49.99"
    assert product.currency == "RON"
    assert product.image_urls == ["https://shop.example/images/book-one.jpg"]
    assert product.confidence >= 0.8


def test_extracts_dom_product_cards() -> None:
    products = extract_products(
        read_fixture("category_cards.html"),
        "https://shop.example/category/books",
    )

    titles = {product.title for product in products}
    assert {"Alpha Book", "Beta Book"}.issubset(titles)
    alpha = next(product for product in products if product.title == "Alpha Book")
    assert alpha.source_url == "https://shop.example/products/alpha"
    assert alpha.price == "39.50"
    assert alpha.currency == "RON"
    assert alpha.image_urls == ["https://shop.example/images/alpha.jpg"]


def test_extracts_next_data_products() -> None:
    products = extract_products(
        read_fixture("next_data.html"),
        "https://shop.example/category/books",
    )

    assert len(products) == 1
    assert products[0].title == "Next Product"
    assert products[0].method == "next-data"


def test_discovers_internal_product_and_pagination_links_only() -> None:
    links = discover_links(
        read_fixture("category_cards.html"),
        "https://shop.example/category/books",
        "https://shop.example/category/books",
    )

    assert "https://shop.example/products/alpha" in links
    assert "https://shop.example/products/beta" in links
    assert "https://shop.example/category/books?page=2" in links
    assert all("other.example" not in link for link in links)
    assert all("/blog/" not in link for link in links)


def test_price_does_not_confuse_model_number_with_price() -> None:
    html = '<article class="product-card" data-sku="x"><h2>Camera 2025</h2><img src="/a.png"><span class="price">49.95 EUR</span></article>'
    (product,) = extract_products(html, "https://shop.example/category")
    assert product.price == "49.95"
    assert product.currency == "EUR"


def test_invalid_non_http_images_and_links_are_skipped() -> None:
    html = '<a href="javascript:void(0)">next</a><a href="ftp://shop.example/product">Product</a><a href="/product/ok">Product</a>'
    assert discover_links(html, "https://shop.example/", "https://shop.example/") == [
        "https://shop.example/product/ok"
    ]
