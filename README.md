# Product Scraper

A small, installable Python CLI for extracting structured product data from public
catalogues and product pages. It supports Schema.org JSON-LD, Next.js embedded
data and HTML product cards, with optional Playwright rendering for JavaScript
pages. It exports portable JSON/NDJSON and optionally saves product images.

## Installation

Python 3.11 or newer is required. Clone this repository, then create a virtual environment:

```bash
git clone https://github.com/emanuelv015/product-scraper.git
cd product-scraper
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install .
```

For optional browser rendering:

```bash
python -m pip install ".[browser]"
python -m playwright install chromium
```

If you already have a compatible Chromium installation, set
`PRODUCT_SCRAPER_CHROMIUM_PATH` to its executable instead.

No API credentials or external database are required. The package is installed
from source; no PyPI publication is implied.

## Usage

Replace the illustrative `shop.example` URL with a public website you have
permission to crawl.

```bash
product-scraper https://shop.example/category/products --max-pages 20 --no-images
```

Multiple start URLs:

```bash
product-scraper https://shop.example/category/books https://shop.example/category/games
```

Use `--render` to explicitly render pages with Chromium, or
`--fresh` to start a new crawl rather than resuming the existing manifest.

The advanced form is useful in scripts:

```bash
product-scraper crawl --url https://shop.example/category/books \
  --out ./scraped_data --max-pages 25 --max-products 300 --delay-ms 1000 \
  --no-images --resume
```

Run `product-scraper --help` or `product-scraper crawl --help` for all options.
Run without arguments in a terminal to launch the interactive prompt.
The module can also be run with `python -m product_scraper`.

## Output

Each origin has an export directory with a crawl manifest, newline-delimited
product records and individual product folders:

```text
scraped_data/
  shop.example/
    crawl_manifest.json
    products.ndjson
    books/
      book-one-<id>/
        product.json
        images/
          1.jpg
```

Records include source/canonical URLs, product title, category, price and
currency (when available), SKU, brand, availability, description, attributes,
image references and extraction method/confidence. Fields may be absent.
Prices extracted from HTML are heuristic: validate them before use.
The manifest tracks visited/queued pages and extracted product IDs.
A fresh crawl replaces the manifest and NDJSON index without deleting old product folders.
Use an empty output directory for a completely independent export.

## Responsible use and limitations

Crawls are limited to the specified origin, check `robots.txt`, and apply
page/product limits and a delay between page requests. The browser does not
navigate to other origins. Image downloads are limited to permitted URLs on the same origin;
use `--no-images` to keep image URLs only. Use reasonable crawl limits and
permission from the site owner. This tool does not log in, bypass CAPTCHA,
evade rate limits or bypass access controls. Product extraction is best effort;
not every website exposes sufficient structured data.

## Development

```bash
python -m pip install -e ".[dev]"
python -m ruff check .
python -m ruff format --check .
python -m pytest
python -m build
```

Tests use synthetic HTML fixtures and local or mocked HTTP responses, not live
retail websites. Browser tests require the optional browser extra and Chromium.

## License

MIT. See [LICENSE](LICENSE).
