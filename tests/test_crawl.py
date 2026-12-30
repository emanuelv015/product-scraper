import json
from contextlib import asynccontextmanager

import httpx
import pytest

from product_scraper.crawler import CrawlConfig, ProductCrawler
from product_scraper.fetcher import FetchError, PageFetcher
from product_scraper.robots import RobotsGuard

ROOT = "https://shop.example"


def html(body):
    return httpx.Response(200, headers={"content-type": "text/html"}, text=body)


def product(title, url):
    data = {
        "@type": "Product",
        "name": title,
        "url": url,
        "offers": {"price": "12.50", "priceCurrency": "EUR"},
        "image": ["/images/item.png", "https://other.example/image.png"],
    }
    return '<script type="application/ld+json">' + json.dumps(data) + "</script>"


@pytest.mark.parametrize(
    "status,allowed", [(404, True), (410, True), (403, False), (503, False)]
)
async def test_robots_status(status, allowed):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(status))
    ) as client:
        guard = RobotsGuard(ROOT, "ProductScraper")
        await guard.load(client)
        assert guard.can_fetch(ROOT + "/product/a") is allowed


async def test_redirect_is_checked_before_network_request():
    requested = []

    def handler(request):
        requested.append(str(request.url))
        return httpx.Response(
            302, headers={"location": "https://other.example/private"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        fetcher = PageFetcher(client=client)
        with pytest.raises(FetchError):
            await fetcher.fetch_static(
                ROOT + "/product/a", lambda url: url.startswith(ROOT + "/")
            )
    assert requested == [ROOT + "/product/a"]


async def test_same_origin_redirect_can_be_followed():
    requested = []

    def handler(request):
        requested.append(request.url.path)
        if request.url.path == "/old":
            return httpx.Response(302, headers={"location": "/product/a"})
        return html(product("A", "/product/a"))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await PageFetcher(client=client).fetch_static(
            ROOT + "/old", lambda _: True
        )
    assert requested == ["/old", "/product/a"]
    assert result.final_url == ROOT + "/product/a"


async def test_crawl_exports_resumes_and_preserves_distinct_products(
    monkeypatch, tmp_path
):
    requested = []
    pages = {
        "/category/a": '<a href="/product/a">A</a><a href="/product/blocked">Blocked</a>',
        "/category/b": '<a href="/product/b">B</a>',
        "/product/a": product("Same title", "/product/a"),
        "/product/b": product("Same title", "/product/b"),
    }

    def handler(request):
        requested.append(str(request.url))
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /product/blocked")
        if request.url.path == "/images/item.png":
            return httpx.Response(
                200, headers={"content-type": "image/png"}, content=b"synthetic-image"
            )
        return html(pages[request.url.path])

    @asynccontextmanager
    async def factory(**kwargs):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            yield PageFetcher(client=client, **kwargs)

    monkeypatch.setattr("product_scraper.crawler.create_fetcher", factory)
    urls = [ROOT + "/category/a", ROOT + "/category/b"]
    config = CrawlConfig(urls, tmp_path, max_pages=10, delay_ms=0, resume=True)
    records = await ProductCrawler(config).run()
    assert len(records) == 2
    assert len({record.id for record in records}) == 2
    assert ROOT + "/product/blocked" not in requested
    assert not any("other.example" in url for url in requested)
    assert all(record.images[0].local_path for record in records)
    export = tmp_path / "shop.example"
    assert len(list(export.glob("*/*/product.json"))) == 2
    assert len((export / "products.ndjson").read_text().splitlines()) == 2
    manifest = json.loads((export / "crawl_manifest.json").read_text())
    assert manifest["product_count"] == 2
    assert manifest["failed_urls"][ROOT + "/product/blocked"] == "blocked-by-robots"
    assert await ProductCrawler(config).run() == []
    assert len((export / "products.ndjson").read_text().splitlines()) == 2
