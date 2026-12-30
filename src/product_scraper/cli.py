from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from rich.console import Console
from rich.prompt import Confirm, IntPrompt, Prompt

from product_scraper.crawler import CrawlConfig, ProductCrawler
from product_scraper.url_utils import normalize_url


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="product-scraper",
        description="Crawl a domain-limited product catalogue and export JSON + images.",
    )
    parser.add_argument(
        "urls",
        nargs="*",
        help="Simple mode: one or more start URLs. If omitted, opens the interactive wizard.",
    )
    parser.add_argument(
        "--out", default="./scraped_data", help="Output directory for simple mode."
    )
    parser.add_argument(
        "--max-pages", type=int, default=100, help="Maximum pages for simple mode."
    )
    parser.add_argument(
        "--max-products",
        type=int,
        default=1000,
        help="Maximum products for simple mode.",
    )
    parser.add_argument(
        "--delay-ms",
        type=int,
        default=800,
        help="Delay between requests for simple mode.",
    )
    parser.add_argument(
        "--render",
        action="store_true",
        help="Force Playwright rendering in simple mode.",
    )
    parser.add_argument(
        "--no-images",
        action="store_true",
        help="Do not download image files in simple mode.",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Do not resume from an existing manifest in simple mode.",
    )

    return parser


def build_crawl_parser() -> argparse.ArgumentParser:
    crawl = argparse.ArgumentParser(
        prog="product-scraper crawl",
        description="Advanced crawl mode for scripts and automation.",
    )
    crawl.add_argument(
        "--url",
        action="append",
        required=True,
        help="Start URL. Repeat for multiple URLs.",
    )
    crawl.add_argument("--out", default="./scraped_data", help="Output directory.")
    crawl.add_argument(
        "--max-pages", type=int, default=100, help="Maximum pages to fetch per domain."
    )
    crawl.add_argument(
        "--max-products",
        type=int,
        default=1000,
        help="Maximum products to save per domain.",
    )
    crawl.add_argument(
        "--delay-ms", type=int, default=800, help="Delay between requests."
    )
    crawl.add_argument(
        "--render",
        action="store_true",
        help="Force Playwright rendering for every page.",
    )
    crawl.add_argument(
        "--no-images",
        action="store_true",
        help="Keep image URLs but do not download files.",
    )
    crawl.add_argument(
        "--resume",
        action="store_true",
        help="Resume from crawl_manifest.json if present.",
    )

    return crawl


async def run_crawl(args: argparse.Namespace) -> int:
    console = Console()
    try:
        urls = [normalize_url(url) for url in args.url]
        if not urls or args.max_pages < 1 or args.max_products < 1 or args.delay_ms < 0:
            raise ValueError(
                "Provide a URL, positive page/product limits, and a non-negative delay."
            )
    except ValueError as exc:
        console.print(f"Error: {exc}", markup=False)
        return 2
    config = CrawlConfig(
        urls=urls,
        output_dir=Path(args.out),
        max_pages=args.max_pages,
        max_products=args.max_products,
        delay_ms=args.delay_ms,
        force_render=args.render,
        download_images=not args.no_images,
        resume=args.resume,
    )
    crawler = ProductCrawler(config, console=console)
    records = await crawler.run()
    console.print(f"[green]Done.[/green] Saved {len(records)} new product records.")
    return 0


async def run_simple(args: argparse.Namespace) -> int:
    urls = args.urls or ask_urls()
    simple_args = argparse.Namespace(
        url=urls,
        out=args.out,
        max_pages=args.max_pages,
        max_products=args.max_products,
        delay_ms=args.delay_ms,
        render=args.render,
        no_images=args.no_images,
        resume=not args.fresh,
    )
    return await run_crawl(simple_args)


def ask_urls() -> list[str]:
    console = Console()
    console.print("[bold cyan]Product Scraper[/bold cyan]")
    console.print("Enter one or more catalogue or product URLs.")

    urls: list[str] = []
    first_url = Prompt.ask("Start URL")
    urls.append(first_url.strip())

    while Confirm.ask("Add another URL?", default=False):
        urls.append(Prompt.ask("Next URL").strip())

    return urls


def enrich_interactive_defaults(args: argparse.Namespace) -> argparse.Namespace:
    if args.urls:
        return args

    scrape_all = Confirm.ask(
        "Use higher crawl limits?",
        default=True,
    )
    if scrape_all:
        args.max_pages = IntPrompt.ask(
            "Maximum pages per origin",
            default=300,
        )
        args.max_products = IntPrompt.ask(
            "Maximum products per origin",
            default=5000,
        )
    else:
        args.max_pages = IntPrompt.ask("Maximum pages", default=25)
        args.max_products = IntPrompt.ask("Maximum products", default=200)

    follow_links = Confirm.ask(
        "Follow pagination and product links?",
        default=True,
    )
    if not follow_links:
        args.max_pages = 1

    args.render = Confirm.ask(
        "Force JavaScript rendering with Playwright?",
        default=False,
    )
    args.no_images = not Confirm.ask("Download product images?", default=True)
    args.out = Prompt.ask("Output directory", default=args.out)
    args.fresh = not Confirm.ask("Resume an existing crawl?", default=True)
    args.delay_ms = IntPrompt.ask("Delay between requests (ms)", default=args.delay_ms)
    return args


def main(argv: list[str] | None = None) -> None:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == "crawl":
        args = build_crawl_parser().parse_args(raw_args[1:])
        raise SystemExit(asyncio.run(run_crawl(args)))

    parser = build_parser()
    if not raw_args and not sys.stdin.isatty():
        parser.print_help()
        raise SystemExit(2)
    args = parser.parse_args(raw_args)
    args = enrich_interactive_defaults(args)
    raise SystemExit(asyncio.run(run_simple(args)))
