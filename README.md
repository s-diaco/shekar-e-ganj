# shekar-e-ganj

A web scraping script for the Digikala "Shekar-e Ganj" competition. It crawls product listings with headless Chrome, downloads product images, and detects images whose border background matches the reference image(s) in `ref_images/`.

## Setup & Usage

### Using `uv` (Recommended)

1. Install `uv` if needed:
   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
2. Install system dependencies:
   - **Ubuntu VPS:**
     ```bash
     sudo apt update && sudo apt install -y tesseract-ocr chromium-browser
     ```
   - **macOS:** Uses built-in Apple `Vision` (`swiftc`) for OCR and Google Chrome; optionally `brew install tesseract` as a fallback.
3. Place one or more reference images in `ref_images/`.
4. Sync dependencies and run the scraper from the repository root:
   ```bash
   uv sync
   uv run shekar-e-ganj
   ```

### Using `pip` / `venv`

1. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
2. Install the package:
   ```bash
   pip install .
   ```
3. Run the scraper:
   ```bash
   shekar-e-ganj
   ```

## Configuration & Output

- **Settings**: Edit `config.json` (`dynamic_url`, `start_page`, `total_pages`, download workers, and background matching thresholds).
- **Background matching**: `match_background` compares the outer border's RGB color distribution and directional stripe texture against every image in `ref_images/`.
- **Output directories**:
  - `images/` — matched images (`{product_code}.jpg`, or `{product_code}_bingo.jpg` if OCR detects only letters `A-Z`/`a-z`)
  - `images_not_matched/` — non-matched images (`img-{index}_{product_code}.jpg` when `save_not_matched` is `true`)
