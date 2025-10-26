from bs4 import BeautifulSoup

from orderlist.scrapers.amazon import _extract_delivery_info


def test_extract_delivery_info_from_primary_block():
    html = (
        '<div id="mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE">'
        "FREE delivery Tuesday, 29 October"
        "</div>"
    )
    soup = BeautifulSoup(html, "lxml")
    price, date = _extract_delivery_info(soup)
    assert price == "FREE"
    assert date == "Tuesday, 29 October"


def test_extract_delivery_info_from_tabular_buybox_rows():
    html = """
    <div id="tabular-buybox">
      <div class="tabular-buybox-container">
        <span class="tabular-buybox-text">Shipping</span>
        <span class="tabular-buybox-text">€ 4,99</span>
      </div>
      <div class="tabular-buybox-container">
        <span class="tabular-buybox-text">Delivery</span>
        <span class="tabular-buybox-text">Delivery Wednesday, 30 October</span>
      </div>
    </div>
    """
    soup = BeautifulSoup(html, "lxml")
    price, date = _extract_delivery_info(soup)
    assert price == "€ 4,99"
    assert date == "Wednesday, 30 October"


def test_extract_delivery_info_for_unavailable_vs_buying_options_mix():
    html_samples = [
        "<div id='availability'>Currently unavailable.</div>",
        "<div id='tabular-buybox'><div class='tabular-buybox-row'><span>Shipping</span><span>See details</span></div></div>",
        """
        <div id="tabular-buybox">
          <div class="tabular-buybox-row">
            <span>Shipping</span>
            <span>EUR 3,90</span>
          </div>
          <div class="tabular-buybox-row">
            <span>Delivery</span>
            <span>Delivery Friday, 31 October</span>
          </div>
        </div>
        """,
    ]
    results = [
        _extract_delivery_info(BeautifulSoup(html, "lxml"))
        for html in html_samples
    ]
    assert results[0] == (None, None)
    assert results[1] == (None, None)
    assert results[2] == ("EUR 3,90", "Friday, 31 October")


def test_extract_delivery_info_handles_lieferung_price_format():
    html = (
        '<div id="mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE">'
        "Lieferung für 8,95 € <span class='a-text-bold'>30. Oktober - 3. November</span>"
        "</div>"
    )
    soup = BeautifulSoup(html, "lxml")
    price, date = _extract_delivery_info(soup)
    assert price == "8,95 €"
    assert date == "30. Oktober - 3. November"
