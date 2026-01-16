import scrapy
import json
import re
from scrapy_playwright.page import PageMethod

class PractoSpider(scrapy.Spider):
    name = "practo"
    
    # --- CONTROL SETTINGS ---
    MAX_PAGES = 1000  # Set this to your desired limit (e.g., 1000)
    # ------------------------

    custom_settings = {
        'TWISTED_REACTOR': 'twisted.internet.asyncioreactor.AsyncioSelectorReactor',
        'DOWNLOAD_HANDLERS': {
            "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
            "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
        },
        'PLAYWRIGHT_LAUNCH_OPTIONS': {
            'headless': False, # KEEPING THIS FALSE AS PER YOUR DISCOVERY
            'args': ['--disable-blink-features=AutomationControlled']
        },
        'FEEDS': {'Coimbatore_doctors_data.csv': {'format': 'csv', 'overwrite': True}},
        'USER_AGENT': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
        'DOWNLOAD_DELAY': 2 
    }

    def start_requests(self):
        url = "https://www.practo.com/coimbatore/doctors"
        yield scrapy.Request(
            url,
            meta={
                "playwright": True,
                "current_page": 1, 
                "playwright_page_methods": [
                    PageMethod("wait_for_selector", "div[data-qa-id='doctor_card']"),
                ],
            },
            callback=self.parse_search
        )

    def parse_search(self, response):
        current_page = response.meta.get("current_page", 1)
        
        all_links = response.css('a::attr(href)').getall()
        doctor_links = list(set([response.urljoin(link) for link in all_links if "/doctor/" in link and "/recommended" not in link]))
        
        self.logger.info(f"--- SCRAPING PAGE {current_page} | FOUND {len(doctor_links)} DOCTORS ---")

        for link in doctor_links:
            yield scrapy.Request(
                link,
                meta={
                    "playwright": True,
                    "playwright_page_methods": [
                        PageMethod("evaluate", "window.scrollBy(0, 600)"),
                        PageMethod("wait_for_timeout", 2000), 
                    ],
                },
                callback=self.parse_profile
            )

        if current_page < self.MAX_PAGES:
            next_page = response.css('a[data-qa-id="pagination_next"]::attr(href)').get()
            if next_page:
                next_url = response.urljoin(next_page)
                yield scrapy.Request(
                    next_url,
                    meta={
                        "playwright": True,
                        "current_page": current_page + 1,
                        "playwright_page_methods": [
                            PageMethod("wait_for_selector", "div[data-qa-id='doctor_card']"),
                        ],
                    },
                    callback=self.parse_search
                )
        else:
            self.logger.info(f"--- LIMIT REACHED: STOPPING AT PAGE {current_page} ---")

    def parse_profile(self, response):
        raw_json = response.css('script[type="application/ld+json"]::text').get()
        if not raw_json: return

        try:
            full_data = json.loads(raw_json)
            doctor = full_data[0] if isinstance(full_data, list) else full_data
            
            # --- DEGREE EXTRACTION (NEW ADDITION) ---
            degree = response.css('p[data-qa-id="doctor-qualifications"]::text').get() or "Not Listed"

            # 1. CLEAN FEES
            raw_fees = doctor.get("priceRange", "")
            fees_num = re.findall(r'\d+', raw_fees)
            clean_fees = fees_num[0] if fees_num else "0"

            # 2. EXPERIENCE LOGIC
            experience = "N/A"
            all_text_nodes = response.css('.c-profile--qualification ::text').getall()
            for i, text in enumerate(all_text_nodes):
                if "Years Experience Overall" in text:
                    potential_numbers = all_text_nodes[i-1] + all_text_nodes[i-2]
                    match = re.search(r'(\d+)', potential_numbers)
                    if match:
                        experience = match.group(1)
                        break

            # 3. YIELD DATA (WITH DEGREE COLUMN)
            yield {
                "Doctor Name": doctor.get("name"),
                "Degree": degree.strip(),
                "Specialization": ", ".join(doctor.get("medicalSpecialty", [])),
                "Consultation Fees": clean_fees,
                "Experience Years": experience,
                "Hospital Name": doctor.get("memberOf", [{}])[0].get("name", "Not Listed"),
                "Locality": doctor.get("address", {}).get("addressLocality"),
                "Full Address": doctor.get("address", {}).get("streetAddress"),
                "Rating %": doctor.get("aggregateRating", {}).get("ratingValue"),
                "Profile URL": response.url.split('?')[0]
            }

        except Exception as e:
            self.logger.error(f"Error: {e}")