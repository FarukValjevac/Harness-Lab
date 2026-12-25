from textkit.core import is_palindrome, title_case, word_count


def test_word_count_simple_sentence() -> None:
    assert word_count("the quick brown fox") == 4


def test_title_case_capitalises_words() -> None:
    assert title_case("hello world") == "Hello World"


def test_is_palindrome_ignores_case_and_spaces() -> None:
    assert is_palindrome("Never odd or even")
    assert not is_palindrome("textkit")
