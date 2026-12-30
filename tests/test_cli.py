from product_scraper.cli import build_crawl_parser, build_parser


def test_simple_url_mode() -> None:
    args = build_parser().parse_args(["https://shop.example/books"])

    assert args.urls == ["https://shop.example/books"]
    assert args.out == "./scraped_data"
    assert args.fresh is False


def test_advanced_crawl_mode() -> None:
    args = build_crawl_parser().parse_args(
        ["--url", "https://shop.example/books", "--max-pages", "10"]
    )

    assert args.url == ["https://shop.example/books"]
    assert args.max_pages == 10
