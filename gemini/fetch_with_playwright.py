
import asyncio
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.goto("https://www.amazon.de/-/en/dp/B079CL1N3J/?coliid=ISEZ2M0F4K1FP&colid=1J2015OBUQCTP&ref_=list_c_wl_lv_ov_lig_dp_it&th=1")
        
        # Click the "See All Buying Options" button
        see_all_options_button = await page.query_selector('#buybox-see-all-buying-choices a')
        if see_all_options_button:
            print("Found 'See All Buying Options' button. Clicking it...")
            await see_all_options_button.click()
            await page.wait_for_load_state("networkidle")
            
            # Get the HTML content of the page
            html = await page.content()
            
            with open("offer_page_playwright.html", "w") as f:
                f.write(html)
            print("Saved offer page content to offer_page_playwright.html")
            
        else:
            print("Did not find 'See All Buying Options' button.")

        await browser.close()

if __name__ == "__main__":
    asyncio.run(main())
