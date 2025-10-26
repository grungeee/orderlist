import httpx
from bs4 import BeautifulSoup

url = "https://www.amazon.de/-/en/dp/B079CL1N3J/?coliid=ISEZ2M0F4K1FP&colid=1J2015OBUQCTP&ref_=list_c_wl_lv_ov_lig_dp_it&th=1"

try:
    with httpx.Client(follow_redirects=True, headers={"user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/118.0.0.0 Safari/537.36"}) as client:
        response = client.get(url)
        response.raise_for_status()
        
        with open("product_page.html", "w") as f:
            f.write(response.text)
        print("Saved page content to product_page.html")

        soup = BeautifulSoup(response.text, "lxml")

        # Check for "See All Buying Options"
        see_all_options_button = soup.select_one("#buybox-see-all-buying-choices a")
        if see_all_options_button:
            print("Found 'See All Buying Options' button.")
            offer_listing_url = "https://www.amazon.de" + see_all_options_button.get('href')
            print(f"Offer listing URL: {offer_listing_url}")

            response = client.get(offer_listing_url)
            response.raise_for_status()

            with open("offer_page.html", "w") as f:
                f.write(response.text)
            print("Saved offer page content to offer_page.html")

            offer_soup = BeautifulSoup(response.text, "lxml")

            all_offers = offer_soup.select("#aod-offer")
            if all_offers:
                print(f"Found {len(all_offers)} offers.")
                for offer in all_offers:
                    print("--- Offer ---")
                    shipping_price_element = offer.select_one('[data-csa-c-type="element"] [dir="auto"] span.a-color-base')
                    shipping_price = shipping_price_element.get_text(strip=True) if shipping_price_element else 'N/A'
                    print(f"Shipping Price: {shipping_price}")

                    delivery_element = offer.select_one('.aod-delivery-promise .a-text-bold')
                    delivery_date = delivery_element.get_text(strip=True) if delivery_element else 'N/A'
                    print(f"Delivery Date: {delivery_date}")
            else:
                print("Could not find any offers on the offer page.")

        else:
            print("Did not find 'See All Buying Options' button.")

except httpx.HTTPStatusError as e:
    print(f"HTTP error occurred: {e}")
except Exception as e:
    print(f"An error occurred: {e}")