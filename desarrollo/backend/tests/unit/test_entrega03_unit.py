from app.services.codigos_srv import CODE_PATTERN, normalize_code


def test_pu07_normalizes_only_surrounding_whitespace_and_uppercases() -> None:
    assert normalize_code(" 6tqjy ") == "6TQJY"
    assert normalize_code("6TqJy") == "6TQJY"
    assert normalize_code("6t-qjy") == "6T-QJY"
    assert CODE_PATTERN.fullmatch(normalize_code(" 6tqjy "))
    assert not CODE_PATTERN.fullmatch(normalize_code("6t-qjy"))
    assert not CODE_PATTERN.fullmatch(normalize_code("0TQJY"))
