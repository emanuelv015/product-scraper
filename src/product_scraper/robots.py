from __future__ import annotations

import urllib.robotparser
from urllib.parse import urljoin

import httpx

from product_scraper.url_utils import same_domain


class RobotsGuard:
    """Fail closed on unavailable or forbidden robots.txt; allow a genuine 404."""

    def __init__(self, root_url: str, user_agent: str) -> None:
        self.root_url = root_url
        self.user_agent = user_agent
        self.parser = urllib.robotparser.RobotFileParser()
        self.loaded = False

    async def load(self, client: httpx.AsyncClient) -> None:
        if self.loaded:
            return
        robots_url = urljoin(self.root_url, "/robots.txt")
        try:
            response = await client.get(robots_url, timeout=10, follow_redirects=False)
            if response.status_code in {404, 410}:
                self.parser.parse([])
            elif response.status_code == 200:
                self.parser.parse(response.text.splitlines())
            else:
                self.parser.parse(["User-agent: *", "Disallow: /"])
        except httpx.HTTPError:
            self.parser.parse(["User-agent: *", "Disallow: /"])
        self.loaded = True

    def can_fetch(self, url: str) -> bool:
        return (
            self.loaded
            and same_domain(url, self.root_url)
            and self.parser.can_fetch(self.user_agent, url)
        )

    def crawl_delay(self) -> float:
        return float(self.parser.crawl_delay(self.user_agent) or 0)
