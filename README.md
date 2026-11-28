# shekar-e-ganj

A web scraping script for the Digikala "Shekar-e Ganj" competition. It crawls product listings with headless Chrome, downloads product images, and detects images whose border background matches the reference image(s) in `ref_images/`.

## Setup & Usage

1. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Place one or more reference images in `ref_images/`.
4. Run the scraper:
   ```bash
   python main.py
   ```

## Configuration & Output

- **Settings**: Edit `config.json` (`dynamic_url`, `total_pages`, download workers, and background matching thresholds).
- **Background matching**: `match_background` compares the outer border's RGB color distribution and directional stripe texture against every image in `ref_images/`.
- **Output directories**:
  - `images/` — matched images (`{product_code}.jpg`)
  - `images_not_matched/` — non-matched images (`img-{index}_{product_code}.jpg`)
