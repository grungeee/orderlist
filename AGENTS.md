# Repository Guidelines

## Project Structure & Data Organization
- `parts.csv` is the single source of truth for orderlist hardware orders; keep the header `name,order_qty,items_qty,notes,url` intact and ensure tab or double-space artifacts are removed before committing.
- Generate everything from a wishlist in one shot with `orderlist --wishlist <wishlist-url> -o parts_generated.csv`. The command refreshes `parts.csv` automatically and writes the fully priced sheet with `Items Qty`, `Price`, `Subtotal`, `Shipping`, `Total`, `Delivery Date`, and `Scraped At`.
- After reviewing prices, adjust `Order Qty` directly inside `parts_generated.csv` and rerun `orderlist parts_generated.csv` to recalculate all totals locally without re-scraping Amazon.
- Use consistent quoting for fields that contain commas or URLs, and prefer UTF-8 plain text when updating supplier notes.
- Store any future support scripts in `scripts/` and narrative context in `docs/`; the existing `universal_coding_assistant_setup_v005.md` captures global setup decisions and should stay readable from the root.

## Build, Test, and Development Commands
- `pipx install csvkit` (once) – installs CLI utilities for CSV hygiene without polluting a project venv.
- `csvstat parts.csv` – quick structural check; confirms column types and highlights unexpected nulls.
- `csvclean --dry-run parts.csv` – reports delimiter or quoting issues; run `--outdir tmp/` only when the output diff will be reviewed.

## Coding Style & Naming Conventions
- Favor explicit, lowercase supplier names in `name`; suffix variants with manufacturer codes rather than parentheses.
- Keep future Python helpers formatted with `black --line-length 100` and linted via `ruff`; name files with snake_case (`scripts/import_farnell.py`).
- Derive branch names from the area of change (`data/add-new-relays`, `automation/scrape-repricing`).

## Testing Guidelines
- When automation is added, place data quality checks under `tests/` using `pytest`; name each file `test_<topic>.py` and assert the four required columns exist.
- Maintain lightweight fixtures in `tests/fixtures/parts_sample.csv` to reproduce validation failures without editing the live list.
- Target 100% coverage for bespoke parsers and a minimum of one regression test per supplier integration.

## Commit & Pull Request Guidelines
- The orderlist folder has no dedicated history yet; begin following Conventional Commits (`feat: add heatsinks from Mouser`) so future automation can parse intent.
- Reference supplier tickets or tracking issues in the body, summarize validation commands, and attach diffs or screenshots for large reorder batches.
- For PRs, include a before/after note for inventory deltas and request review from at least one logistics maintainer before merge.
