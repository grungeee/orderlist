# Local Development

## Prerequisites

- Python 3.11 or newer.
- `pipx` (optional) to install csvkit for CSV validation: `pipx install csvkit`.
- A Notion integration with database permissions when syncing is required.

## Bootstrap Steps

```bash
./scripts/bootstrap.sh
cp .env.example .env  # then populate credentials
```

## Running Scrapes

```bash
orderlist --wishlist https://www.amazon.de/hz/wishlist/... -o parts_generated.csv
orderlist parts_generated.csv -o parts_generated.csv  # re-run after editing Order Qty
orderlist --push-to-notion
orderlist --notify-webhook
```

The wishlist command imports every item, rewrites `parts.csv`, and immediately
scrapes Amazon to produce `parts_generated.csv` populated with `Price`,
`Subtotal`, `Shipping`, `Total`, `Delivery Date` (Today/Tomorrow/in N days,
DD/MM/YYYY), and `Scraped At`. After the file exists you can tweak `Order Qty`
by hand and re-run `orderlist parts_generated.csv -o parts_generated.csv` to
recalculate totals locally without hitting Amazon again. The optional flags
push the latest quote data to Notion or a webhook.

## Adding Items to the Amazon Cart

The helper below replays the “Add to Cart” form for every row in `parts.csv`,
using the total quantity `order_qty * items_qty`. An authenticated Amazon session
cookie is required so the requests go into your own cart.

1. Log in to Amazon in your browser.
2. Open DevTools → Network, reload a product page, pick any request to `amazon.de`,
   and copy the `Cookie` header (right-click → Copy → Copy request headers).
3. Run:

```bash
python scripts/add_to_cart.py --cookie-header 'session-id=...; session-token=...; ...'
```

Alternatively, place the header in a file and pass `--cookie-file path/to/cookie.txt`.
Use `--delay` to slow down requests (default 2 seconds) if Amazon rate-limits the cart API.
Use a dedicated Amazon account and rotate the cookie often; anyone with access to
the header can act as that user.

### Fetching Cookies Automatically

Instead of copying the header manually you can pull it from a local browser profile:

```bash
fetchcookies --browser chrome --domain amazon.de > .tmp_cookie
python scripts/add_to_cart.py --cookie-file .tmp_cookie
```

Supported browsers: Chrome/Chromium/Brave/Edge/Opera/OperaGX/Vivaldi/Firefox/LibreWolf/Safari,
plus aliases such as `zen` (mapped to Firefox). Supply
`--profile` when you use a non-default profile (e.g., `--profile "Profile 2"`).

## Receiving Webhook Events Locally

Run the lightweight server included in `scripts/webhook_receiver.py`:

```bash
python scripts/webhook_receiver.py --port 8000 --path /hooks/orderlist
```

Set `EVENT_WEBHOOK_URL=http://localhost:8000/hooks/orderlist` in `.env`, then call:

```bash
orderlist --notify-webhook
```

Each payload is printed to stdout so you can inspect the JSON captured from the scraper.

## Environment Variables

- `NOTION_TOKEN`, `NOTION_DATABASE_ID`: required for Notion sync.
- `AMAZON_USER_AGENT`: rotate as needed to mimic a real browser agent string.
- `AMAZON_REQUEST_TIMEOUT`: adjust when Amazon responses are slow.
- `EVENT_WEBHOOK_URL`: optional endpoint that receives a JSON payload when `--notify-webhook` is used.

### Production / Remote Options

- Use a tunnel (for example `ngrok`) to expose your local receiver: `ngrok http 8000`.
- Deploy the same handler behind a small service (FastAPI, Flask, API Gateway + Lambda)
and set `EVENT_WEBHOOK_URL` to the public HTTPS endpoint.

## Notes on Amazon Scraping

- Respect Amazon's Terms of Service; use the tool for internal analysis only.
- Rate-limit requests manually by editing `scrapers/amazon.py` if you encounter throttling.
- Selectors in `scrapers/amazon.py` may need adjustments when Amazon updates its layout.
