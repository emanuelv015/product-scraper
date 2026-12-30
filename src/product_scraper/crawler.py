from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from rich.console import Console

from product_scraper.extractors import discover_links, extract_products
from product_scraper.fetcher import DEFAULT_USER_AGENT, create_fetcher
from product_scraper.models import CrawlManifest, ProductRecord
from product_scraper.robots import RobotsGuard
from product_scraper.storage import ProductStorage
from product_scraper.url_utils import normalize_url, same_domain


@dataclass(frozen=True)
class CrawlConfig:
    urls: list[str]
    output_dir: Path
    max_pages: int = 100
    max_products: int = 1000
    delay_ms: int = 800
    force_render: bool = False
    download_images: bool = True
    resume: bool = False
    user_agent: str = DEFAULT_USER_AGENT

    def __post_init__(self) -> None:
        if (
            not self.urls
            or self.max_pages < 1
            or self.max_products < 1
            or self.delay_ms < 0
        ):
            raise ValueError(
                "Provide a URL, positive crawl limits, and a non-negative delay."
            )


class ProductCrawler:
    def __init__(self, config: CrawlConfig, console: Console | None = None) -> None:
        self.config = config
        self.console = console or Console()
        self.storage = ProductStorage(
            config.output_dir, download_images=config.download_images
        )

    async def run(self) -> list[ProductRecord]:
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for url in self.config.urls:
            normalized = normalize_url(url)
            parsed = urlparse(normalized)
            groups[(parsed.scheme, parsed.netloc)].append(normalized)
        all_records: list[ProductRecord] = []
        for urls in groups.values():
            all_records.extend(await self._crawl_domain(list(dict.fromkeys(urls))))
        return all_records

    async def _crawl_domain(self, start_urls: list[str]) -> list[ProductRecord]:
        root = start_urls[0]
        if self.config.resume:
            manifest = self.storage.load_manifest(root)
        else:
            manifest = CrawlManifest()
            self.storage.reset_export(root)

        visited = set(manifest.visited_urls)
        saved = set(manifest.product_urls)
        queue = deque(
            dict.fromkeys(
                manifest.queued_urls + [url for url in start_urls if url not in visited]
            )
        )
        manifest.start_urls = list(dict.fromkeys(manifest.start_urls + start_urls))
        records: list[ProductRecord] = []

        async with create_fetcher(
            user_agent=self.config.user_agent, force_render=self.config.force_render
        ) as fetcher:
            guard = RobotsGuard(root, self.config.user_agent)
            await guard.load(fetcher.client)
            delay = max(self.config.delay_ms / 1000, guard.crawl_delay())

            while (
                queue
                and len(visited) < self.config.max_pages
                and len(saved) < self.config.max_products
            ):
                url = queue.popleft()
                if url in visited or not same_domain(url, root):
                    continue
                visited.add(url)
                if not guard.can_fetch(url):
                    manifest.failed_urls[url] = "blocked-by-robots"
                    self._persist_progress(root, manifest, visited, queue, saved)
                    continue

                self.console.log(f"Fetching {url}", markup=False)
                try:
                    page = await fetcher.fetch(url, guard.can_fetch)
                    final_url = normalize_url(page.final_url)
                    if not guard.can_fetch(final_url):
                        raise ValueError(
                            "Final page is outside the permitted crawl scope"
                        )
                    visited.add(final_url)
                    for candidate in extract_products(page.html, final_url):
                        if not same_domain(candidate.source_url, root):
                            continue
                        identity = candidate.canonical_url or candidate.source_url
                        if not same_domain(identity, root):
                            identity = candidate.source_url
                            candidate.canonical_url = None
                        key = product_key(identity, candidate.title)
                        if key in saved:
                            continue
                        record = await self.storage.save_product(
                            root, candidate, fetcher.client, guard.can_fetch
                        )
                        records.append(record)
                        saved.add(key)
                        self.console.log(f"Saved product: {record.title}", markup=False)
                        if len(saved) >= self.config.max_products:
                            break

                    for link in discover_links(page.html, final_url, root):
                        if link not in visited and link not in queue:
                            queue.append(link)
                except Exception as exc:
                    manifest.failed_urls[url] = str(exc)

                self._persist_progress(root, manifest, visited, queue, saved)
                if queue and delay > 0:
                    await asyncio.sleep(delay)

        # Write even an empty/all-blocked crawl so the outcome is inspectable.
        self._persist_progress(root, manifest, visited, queue, saved)
        return records

    def _persist_progress(
        self,
        root: str,
        manifest: CrawlManifest,
        visited: set[str],
        queue: deque[str],
        product_urls: set[str],
    ) -> None:
        manifest.visited_urls = sorted(visited)
        manifest.queued_urls = list(queue)
        manifest.product_urls = sorted(product_urls)
        manifest.product_count = len(product_urls)
        manifest.updated_at = datetime.now(timezone.utc)
        self.storage.save_manifest(root, manifest)


def product_key(source_url: str, title: str) -> str:
    return f"{source_url}#{title.strip().lower()}"
