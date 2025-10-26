from decimal import Decimal

from orderlist.cli import _parse_money_value


def test_parse_money_value_supports_period_decimal():
    assert _parse_money_value("€ 12.34") == Decimal("12.34")


def test_parse_money_value_supports_comma_decimal():
    assert _parse_money_value("€ 12,34") == Decimal("12.34")


def test_parse_money_value_supports_integer_amount():
    assert _parse_money_value("€ 19") == Decimal("19")


def test_parse_money_value_supports_thousands_with_comma_decimal():
    assert _parse_money_value("€ 1.234,56") == Decimal("1234.56")


def test_parse_money_value_supports_thousands_with_dot_decimal():
    assert _parse_money_value("€ 1,234.56") == Decimal("1234.56")
