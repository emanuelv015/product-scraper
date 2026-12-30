from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx

from product_scraper.models import (
    CrawlManifest,
    ExtractionInfo,
    ProductCandidate,
    ProductImage,
    ProductRecord,
)
from product_scraper.url_utils import domain_slug, product_id, safe_slug


class ProductStorage:
    def __init__(self, output_dir: Path, download_images: bool = True) -> None:
        self.output_dir = output_dir
        self.download_images = download_images

    def domain_dir(self, root_url: str) -> Path:
        parsed = urlparse(root_url)
        name = (parsed.hostname or "site").replace(":", "-")
        if parsed.port:
            name += f"-{parsed.port}"
        if parsed.scheme == "http":
            name += "-http"
        return self.output_dir / name

    def manifest_path(self, root_url: str) -> Path:
        return self.domain_dir(root_url) / "crawl_manifest.json"

    def ndjson_path(self, root_url: str) -> Path:
        return self.domain_dir(root_url) / "products.ndjson"

    def load_manifest(self, root_url: str) -> CrawlManifest:
        path = self.manifest_path(root_url)
        if not path.exists():
            return CrawlManifest()
        return CrawlManifest.model_validate_json(path.read_text(encoding="utf-8"))

    def save_manifest(self, root_url: str, manifest: CrawlManifest) -> None:
        path = self.manifest_path(root_url)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(path)

    def reset_export(self, root_url: str) -> None:
        # Never recursively delete a user-provided output directory.
        self.manifest_path(root_url).unlink(missing_ok=True)
        self.ndjson_path(root_url).unlink(missing_ok=True)

    async def save_product(
        self,
        root_url: str,
        candidate: ProductCandidate,
        client: httpx.AsyncClient,
        allowed: Callable[[str], bool],
    ) -> ProductRecord:
        domain = domain_slug(root_url)
        category = safe_slug(candidate.category or "uncategorized", "category")
        record_id = product_id(
            domain, candidate.canonical_url or candidate.source_url, candidate.title
        )
        product_dir = self.domain_dir(root_url) / category / record_id
        product_dir.mkdir(parents=True, exist_ok=True)

        images = await self._materialize_images(candidate, product_dir, client, allowed)
        record = ProductRecord(
            id=record_id,
            source_url=candidate.source_url,
            canonical_url=candidate.canonical_url,
            domain=domain,
            category=category,
            breadcrumbs=candidate.breadcrumbs,
            title=candidate.title,
            brand=candidate.brand,
            sku=candidate.sku,
            price=candidate.price,
            currency=candidate.currency,
            availability=candidate.availability,
            description=candidate.description,
            short_description=candidate.short_description,
            images=images,
            attributes=candidate.attributes,
            extraction=ExtractionInfo(
                confidence=candidate.confidence,
                method=candidate.method,
                warnings=candidate.warnings,
            ),
        )
        payload = record.model_dump(mode="json")
        (product_dir / "product.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._append_ndjson(root_url, payload)
        return record

    async def _materialize_images(
        self,
        candidate: ProductCandidate,
        product_dir: Path,
        client: httpx.AsyncClient,
        allowed: Callable[[str], bool],
    ) -> list[ProductImage]:
        images: list[ProductImage] = []
        seen: set[str] = set()
        image_dir = product_dir / "images"
        for index, url in enumerate(candidate.image_urls, start=1):
            if url in seen:
                continue
            seen.add(url)
            alt = candidate.image_alts.get(url)
            local_path: str | None = None
            digest: str | None = None
            if self.download_images and allowed(url):
                local_path, digest = await self._download_image(
                    url, image_dir, index, client
                )
            images.append(
                ProductImage(
                    source_url=url,
                    local_path=local_path,
                    alt=alt,
                    hash=digest,
                )
            )
        return images

    async def _download_image(
        self,
        url: str,
        image_dir: Path,
        index: int,
        client: httpx.AsyncClient,
    ) -> tuple[str | None, str | None]:
        try:
            async with client.stream(
                "GET", url, timeout=20, follow_redirects=False
            ) as response:
                if response.status_code != 200:
                    return None, None
                content_type = (
                    response.headers.get("content-type", "").split(";")[0].lower()
                )
                extension = {
                    "image/jpeg": ".jpg",
                    "image/jpg": ".jpg",
                    "image/png": ".png",
                    "image/webp": ".webp",
                    "image/gif": ".gif",
                    "image/avif": ".avif",
                }.get(content_type)
                if not extension:
                    return None, None
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 10 * 1024 * 1024:
                        return None, None
        except httpx.HTTPError:
            return None, None

        digest = hashlib.sha256(data).hexdigest()
        image_dir.mkdir(parents=True, exist_ok=True)
        path = image_dir / f"{index}{extension}"
        path.write_bytes(data)
        return path.relative_to(self.output_dir).as_posix(), digest

    def _append_ndjson(self, root_url: str, payload: dict[str, object]) -> None:
        path = self.ndjson_path(root_url)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False))
            handle.write("\n")
