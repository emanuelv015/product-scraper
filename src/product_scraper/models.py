from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field, HttpUrl


class ProductImage(BaseModel):
    source_url: str
    local_path: str | None = None
    alt: str | None = None
    hash: str | None = None


class ExtractionInfo(BaseModel):
    confidence: float = Field(ge=0, le=1)
    method: str
    warnings: list[str] = Field(default_factory=list)
    scraped_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ProductRecord(BaseModel):
    id: str
    source_url: str
    canonical_url: str | None = None
    domain: str
    category: str
    breadcrumbs: list[str] = Field(default_factory=list)
    title: str
    brand: str | None = None
    sku: str | None = None
    price: str | None = None
    currency: str | None = None
    availability: str | None = None
    description: str | None = None
    short_description: str | None = None
    images: list[ProductImage] = Field(default_factory=list)
    attributes: dict[str, Any] = Field(default_factory=dict)
    extraction: ExtractionInfo


class ProductCandidate(BaseModel):
    source_url: str
    canonical_url: str | None = None
    category: str | None = None
    breadcrumbs: list[str] = Field(default_factory=list)
    title: str
    brand: str | None = None
    sku: str | None = None
    price: str | None = None
    currency: str | None = None
    availability: str | None = None
    description: str | None = None
    short_description: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    image_alts: dict[str, str] = Field(default_factory=dict)
    attributes: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(ge=0, le=1)
    method: str
    warnings: list[str] = Field(default_factory=list)


class CrawlManifest(BaseModel):
    start_urls: list[str] = Field(default_factory=list)
    visited_urls: list[str] = Field(default_factory=list)
    queued_urls: list[str] = Field(default_factory=list)
    product_urls: list[str] = Field(default_factory=list)
    failed_urls: dict[str, str] = Field(default_factory=dict)
    product_count: int = 0
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class PageFetch(BaseModel):
    url: HttpUrl
    final_url: str
    html: str
    rendered: bool = False
    status_code: int | None = None
