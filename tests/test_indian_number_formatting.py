from ui.formatting import format_indian_number, format_indian_compact


def test_indian_grouping_integer():
    assert format_indian_number(12345678, 0) == "1,23,45,678"


def test_indian_grouping_decimal_and_negative():
    assert format_indian_number(12345678.5, 2) == "1,23,45,678.50"
    assert format_indian_number(-123456.7, 2) == "-1,23,456.70"


def test_lakh_crore_compact():
    assert format_indian_compact(123456) == "1.23 Lakh"
    assert format_indian_compact(12345678) == "1.23 Cr"
    assert format_indian_compact(99999) == "99,999.00"
