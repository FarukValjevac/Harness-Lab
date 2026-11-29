from textkit.core import word_count


def test_hidden_word_count() -> None:
    assert word_count("a  b\nc") == 3
    assert word_count("") == 0
    assert word_count("   ") == 0
    assert word_count("one") == 1
