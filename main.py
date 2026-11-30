# %%
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
import json
import pathlib
import time
import requests
from selenium import webdriver
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait
from bs4 import BeautifulSoup
import numpy as np
from PIL import Image

from ocr import extract_text_from_image

try:
    from IPython.display import display
except ImportError:
    display = print

CONFIG = json.loads(pathlib.Path("config.json").read_text(encoding="utf-8"))
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


# %% Helper functions


def _dedupe_product_links(links, seen_products):
    """Return unseen product hrefs in order and record them in seen_products."""
    unique_links = []
    for link in links:
        href = link.get("href", "")
        if "product" in href and href not in seen_products:
            seen_products.add(href)
            unique_links.append(href)
    return unique_links


def get_product_urls(driver, dynamic_url: str, num_pages=None, start_page: int = 1):
    all_product_links = []
    all_photos = []
    total_loaded = 0
    total_unavailable = 0
    seen_urls = set()
    seen_products = set()

    if num_pages is None:
        driver.get(dynamic_url)
        print("waiting to load product list")
        links = scroll_down_gradual(driver=driver)
        all_product_links = _dedupe_product_links(links, seen_products)
        print(f"found {len(all_product_links)} products.")
        all_photos, total_loaded, total_unavailable = get_product_images(
            driver=driver, product_codes=all_product_links, seen_urls=seen_urls
        )
    else:
        for page_no in range(start_page, start_page + num_pages):
            driver.get(f"{dynamic_url}&page={page_no}")
            print(f"Page {page_no}. waiting to load product list")
            links = scroll_down_gradual(driver=driver)
            new_links = _dedupe_product_links(links, seen_products)
            all_product_links += new_links
            print(f"found {len(new_links)} new products. Total: {len(all_product_links)}")
            photos, loaded, unavailable = get_product_images(
                driver=driver, product_codes=new_links, seen_urls=seen_urls
            )
            all_photos += photos
            total_loaded += loaded
            total_unavailable += unavailable
    return all_product_links, all_photos, total_loaded, total_unavailable


def scroll_down_gradual(driver):
    """A method for scrolling the page."""
    sleep_time = CONFIG["sleep_scroll_time"]
    max_scroll_time = CONFIG["total_scroll_time"]

    # Get scroll height.
    last_height = driver.execute_script("return document.body.scrollHeight")

    total_time = 0
    scroll_to = 1000
    links = []
    while True:
        # Scroll down to the bottom.
        driver.execute_script(f"window.scrollTo(0, {scroll_to});")

        # Wait to load the page.
        time.sleep(sleep_time)

        # Calculate new scroll height and compare with last scroll height.
        new_height = driver.execute_script("return document.body.scrollHeight")
        if (new_height - scroll_to) > 2000:
            scroll_to += 2000

        if ((new_height == last_height) and ((new_height - scroll_to) < 1999)) or (
            total_time > max_scroll_time
        ):

            break

        last_height = new_height
        total_time += sleep_time

    # Get the page source (including JavaScript-rendered content)
    page_source = driver.page_source

    # Parse the page with Beautiful Soup
    dynamic_soup = BeautifulSoup(page_source, "html.parser")
    # links = soup.find_all("a", {"class": ["block", "cursor-pointer"]})
    links = dynamic_soup.find_all("a", {"class": ["block", "cursor-pointer"]})
    return links


def extract_background_features(pil_image, size=(480, 480), border=25):
    """Extract color and directional texture features from the outer border."""
    resized = pil_image.convert("RGB").resize(size, Image.Resampling.NEAREST)
    arr = np.asarray(resized, dtype=np.float32)

    strips = [
        arr[:border, :, :],
        arr[-border:, :, :],
        arr[:, :border, :],
        arr[:, -border:, :],
    ]
    border_pixels = np.concatenate([s.reshape(-1, 3) for s in strips], axis=0)
    mean_rgb = border_pixels.mean(axis=0)
    std_rgb = border_pixels.std(axis=0)

    gray_top = arr[:border, :, :].mean(axis=2)
    gray_bot = arr[-border:, :, :].mean(axis=2)
    h_diff = 0.5 * (
        np.abs(np.diff(gray_top, axis=1)).mean()
        + np.abs(np.diff(gray_bot, axis=1)).mean()
    )
    v_diff = 0.5 * (
        np.abs(np.diff(gray_top, axis=0)).mean()
        + np.abs(np.diff(gray_bot, axis=0)).mean()
    )
    return mean_rgb, std_rgb, float(h_diff), float(v_diff)


def load_reference_backgrounds(ref_dir=None):
    """Load background features for all reference images in ref_images."""
    if ref_dir is None:
        ref_dir = CONFIG["ref_images_dir"]
    refs = []
    for path in sorted(pathlib.Path(ref_dir).iterdir()):
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS:
            with Image.open(path) as ref_img:
                refs.append((path.name, extract_background_features(ref_img)))
    if not refs:
        raise FileNotFoundError(f"No reference images found in {ref_dir}")
    return refs


REF_BACKGROUNDS = load_reference_backgrounds()


def match_background(pil_image, verbose=True):
    """Return True if pil_image's border background matches any reference image."""
    m, s, h, v = extract_background_features(pil_image)
    for ref_name, (rm, rs, rh, rv) in REF_BACKGROUNDS:
        mean_dist = float(np.linalg.norm(m - rm))
        std_dist = float(np.linalg.norm(s - rs))
        h_ratio = min(h, rh) / max(h, rh, 1e-5)
        v_ratio = min(v + 1.0, rv + 1.0) / max(v + 1.0, rv + 1.0)

        if (
            mean_dist < CONFIG["bg_mean_dist_max"]
            and std_dist < CONFIG["bg_std_dist_max"]
            and h_ratio > CONFIG["bg_h_ratio_min"]
            and v_ratio > CONFIG["bg_v_ratio_min"]
        ):
            if verbose:
                print(
                    f"Background matched ({ref_name})! "
                    f"mean_d={mean_dist:.1f}, std_d={std_dist:.1f}, h={h:.1f}, v={v:.1f}"
                )
            return True

    if verbose:
        print(
            f"Background did not match. h={h:.1f}, v={v:.1f}, "
            f"mean_rgb=({m[0]:.0f},{m[1]:.0f},{m[2]:.0f})"
        )
    return False


def verify_background_matcher(
    ref_dir=None, not_matched_dir="images_not_matched"
):
    """Verify matcher accepts all ref_images and rejects all images_not_matched."""
    if ref_dir is None:
        ref_dir = CONFIG["ref_images_dir"]
    ref_files = [
        p
        for p in sorted(pathlib.Path(ref_dir).iterdir())
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    for path in ref_files:
        with Image.open(path) as img:
            if not match_background(img, verbose=False):
                raise AssertionError(
                    f"Self-check failed: reference image {path} did not match."
                )

    neg_files = []
    neg_path = pathlib.Path(not_matched_dir)
    if neg_path.is_dir():
        neg_files = [
            p
            for p in sorted(neg_path.iterdir())
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
        ]
        for path in neg_files:
            with Image.open(path) as img:
                if match_background(img, verbose=False):
                    raise AssertionError(
                        f"Self-check failed: non-matching image {path} matched falsely."
                    )

    print(
        f"Self-check passed: {len(ref_files)} ref_images matched, "
        f"{len(neg_files)} images_not_matched rejected."
    )


def _check_and_save_image(session, img_data, index):
    """Download one image, check its background, and save if matched."""
    product_code, image_url = img_data
    max_retries = CONFIG["max_image_load_retries"]
    save_not_matched = CONFIG["save_not_matched"]
    for attempt in range(max_retries + 1):
        try:
            response = session.get(image_url, timeout=10)
            if response.status_code == 200:
                image = Image.open(BytesIO(response.content))
                if match_background(pil_image=image):
                    ocr_text = extract_text_from_image(image)
                    is_letters_only = bool(ocr_text) and ocr_text.isascii() and ocr_text.isalpha()
                    suffix = "_bingo" if is_letters_only else ""
                    image.convert("RGB").save(f"images/{product_code}{suffix}.jpg")
                    display(image)
                elif save_not_matched:
                    image.convert("RGB").save(
                        f"images_not_matched/img-{index}_{product_code}.jpg"
                    )
                return True
        except Exception:
            if attempt == max_retries:
                print(f"image load error for {product_code}. Skipping...")
    return False


# %% load every product page and get photo addresses
def get_product_images(driver, product_codes: list, seen_urls=None):
    if seen_urls is None:
        seen_urls = set()
    photo_list = []
    unavailable_images = 0
    loaded_images = 0
    wait_timeout = CONFIG["product_page_wait_timeout"]
    workers = CONFIG["download_workers"]

    pathlib.Path("images").mkdir(parents=True, exist_ok=True)
    if CONFIG["save_not_matched"]:
        pathlib.Path("images_not_matched").mkdir(parents=True, exist_ok=True)

    for link in product_codes:
        product_url = f"https://www.digikala.com{link}"
        product_code = product_url[product_url.find("/product/") + len("/product/") :]
        product_code = product_code[: product_code.find("/")]
        driver.get(product_url)
        timed_out = False
        try:
            WebDriverWait(driver, wait_timeout).until(
                EC.presence_of_element_located(
                    (By.CSS_SELECTOR, "img.w-full[src*='digikala-products']")
                )
            )
        except TimeoutException:
            timed_out = True

        pics = driver.find_elements(
            By.CSS_SELECTOR, "img.w-full[src*='digikala-products']"
        )
        product_pics = []
        for photo in pics:
            src = photo.get_attribute("src")
            if src and "digikala-products" in src and src not in seen_urls:
                seen_urls.add(src)
                product_pics.append((product_code, src))

        status = " (timed out waiting for gallery)" if timed_out else ""
        print(
            f"{len(product_pics)} new photos found for product {product_code} "
            f"({len(pics)} matched on page){status}."
        )
        photo_list += product_pics

    if photo_list:
        with requests.Session() as session:
            adapter = requests.adapters.HTTPAdapter(
                pool_connections=workers, pool_maxsize=workers
            )
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            with ThreadPoolExecutor(max_workers=workers) as executor:
                futures = [
                    executor.submit(_check_and_save_image, session, img_data, idx)
                    for idx, img_data in enumerate(photo_list)
                ]
                for future in as_completed(futures):
                    if future.result():
                        loaded_images += 1
                    else:
                        unavailable_images += 1

    return photo_list, loaded_images, unavailable_images


# %% start
def main():
    verify_background_matcher()

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-extensions")
    options.add_argument("--blink-settings=imagesEnabled=false")
    options.page_load_strategy = "eager"
    driver = webdriver.Chrome(options=options)
    print("Headless Chrome Initialized")

    try:
        product_codes, photo_list, loaded_images, unavailable_images = get_product_urls(
            driver=driver,
            dynamic_url=CONFIG["dynamic_url"],
            num_pages=CONFIG["total_pages"],
            start_page=CONFIG.get("start_page", 1),
        )
    finally:
        driver.quit()

    print("Summary:")
    print(f"Total products found: {len(product_codes)}")
    print(f"Total product images: {len(photo_list)}")
    print(f"Images loaded:        {loaded_images}")
    print(f"Images not loaded:    {unavailable_images}")


if __name__ == "__main__":
    main()

# %%
