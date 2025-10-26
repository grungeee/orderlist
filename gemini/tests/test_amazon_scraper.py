from orderlist.scrapers.amazon import _extract_pack_quantity


def test_extract_pack_quantity_from_stueck():
    text = "12 Stück Schwarz Kunststoff Sterngriffmutter Innengewinde M8"
    assert _extract_pack_quantity(text) == 12


def test_extract_pack_quantity_from_x_notation():
    text = "AUPROTEC 100x Gabelkabelschuhe 0,5-1,5 mm²"
    assert _extract_pack_quantity(text) == 100


def test_extract_pack_quantity_ignores_dimensions():
    text = "Lumonic 10m EPDM Dichtungsband 20mm x 2mm"
    assert _extract_pack_quantity(text) is None
