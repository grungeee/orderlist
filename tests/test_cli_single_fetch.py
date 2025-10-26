from orderlist.cli import _derive_name_from_url, _single_request_from_args


def test_single_request_defaults_to_slug_name():
    url = "https://www.amazon.de/example-product-123/dp/B079CL1N3J/"
    req = _single_request_from_args(url, name=None, quantity=2, items_quantity=3)
    assert "example product 123" in req.name.lower()
    assert req.quantity == 2
    assert req.items_quantity == 3


def test_single_request_coerces_invalid_values():
    req = _single_request_from_args("https://amazon.com/foo", name="", quantity=0, items_quantity=-5)
    assert req.quantity == 1
    assert req.items_quantity == 1


def test_derive_name_from_url_handles_missing_slug():
    name = _derive_name_from_url("https://www.amazon.com/")
    assert name == "www.amazon.com"
