from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from product_scraper.models import PageFetch
from product_scraper.url_utils import normalize_url

DEFAULT_USER_AGENT = "ProductScraper/0.1"


class FetchError(RuntimeError):
    pass


class PageFetcher:
    def __init__(
        self,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout_seconds: float = 20,
        force_render: bool = False,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.force_render = force_render
        self.client = client or httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout_seconds,
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en;q=0.9",
            },
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    @retry(
        retry=retry_if_exception_type(httpx.TransportError),
        wait=wait_exponential(multiplier=0.5, min=0.5, max=8),
        stop=stop_after_attempt(3),
        reraise=True,
    )
    async def fetch_static(self, url: str, allowed: Callable[[str], bool]) -> PageFetch:
        current = url
        for _ in range(6):
            if not allowed(current):
                raise FetchError("URL or redirect is outside the permitted crawl scope")
            response = await self.client.get(current, follow_redirects=False)
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    raise FetchError("Redirect without a Location header")
                current = normalize_url(location, current)
                continue
            if response.status_code >= 400:
                raise FetchError(f"HTTP {response.status_code}")
            content_type = response.headers.get("content-type", "")
            if (
                "text/html" not in content_type
                and "application/xhtml" not in content_type
            ):
                raise FetchError(f"Not HTML: {content_type}")
            return PageFetch(
                url=url,
                final_url=str(response.url),
                html=response.text,
                rendered=False,
                status_code=response.status_code,
            )
        raise FetchError("Too many redirects")

    async def fetch(self, url: str, allowed: Callable[[str], bool]) -> PageFetch:
        page = await self.fetch_static(url, allowed)
        if self.force_render:
            return await self.fetch_rendered(page.final_url, allowed)
        if should_render(page.html):
            try:
                return await self.fetch_rendered(page.final_url, allowed)
            except Exception:
                # The browser extra is optional; the successful static response is retained.
                return page
        return page

    async def fetch_rendered(
        self, url: str, allowed: Callable[[str], bool]
    ) -> PageFetch:
        if not allowed(url):
            raise FetchError("URL is outside the permitted crawl scope")
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise FetchError(
                "Install the browser extra and Chromium to render pages"
            ) from exc

        async with async_playwright() as playwright:
            executable = os.environ.get("PRODUCT_SCRAPER_CHROMIUM_PATH")
            options = {"executable_path": executable} if executable else {}
            browser = await playwright.chromium.launch(headless=True, **options)
            try:
                context = await browser.new_context(
                    user_agent=self.user_agent, service_workers="block"
                )
                page = await context.new_page()

                # Fetch without automatically following redirects. Browser traffic
                # is restricted to public GET/HEAD resources within the crawl scope.
                async def guard_route(route):
                    if not allowed(route.request.url) or route.request.method not in {
                        "GET",
                        "HEAD",
                    }:
                        await route.abort()
                        return
                    try:
                        response = await route.fetch(max_redirects=0)
                        if 300 <= response.status < 400:
                            await route.abort()
                        else:
                            await route.fulfill(response=response)
                    except Exception:
                        await route.abort()

                async def block_socket(socket):
                    await socket.close()

                await context.route("**/*", guard_route)
                await context.route_web_socket("**/*", block_socket)
                response = await page.goto(
                    url,
                    wait_until="domcontentloaded",
                    timeout=int(self.timeout_seconds * 1000),
                )
                if not allowed(page.url):
                    raise FetchError(
                        "Browser navigation left the permitted crawl scope"
                    )
                if response and response.status >= 400:
                    raise FetchError(f"HTTP {response.status}")
                try:
                    await page.wait_for_load_state("networkidle", timeout=2500)
                except Exception:
                    pass
                if not allowed(page.url):
                    raise FetchError(
                        "Browser navigation left the permitted crawl scope"
                    )
                return PageFetch(
                    url=url,
                    final_url=page.url,
                    html=await page.content(),
                    rendered=True,
                    status_code=response.status if response else None,
                )
            finally:
                await browser.close()


def should_render(html: str) -> bool:
    lowered = html.lower()
    js_markers = ("__next_data__", "window.__nuxt__", 'id="root"', 'id="app"')
    product_markers = ("schema.org/product", '"@type":"product', '"@type": "product')
    return any(marker in lowered for marker in js_markers) and not any(
        marker in lowered for marker in product_markers
    )


@asynccontextmanager
async def create_fetcher(**kwargs):
    fetcher = PageFetcher(**kwargs)
    try:
        yield fetcher
    finally:
        await fetcher.aclose()
