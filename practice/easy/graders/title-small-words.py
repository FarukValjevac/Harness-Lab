from textkit.core import title_case


def test_hidden_title_case() -> None:
    assert title_case("the lord of the rings") == "The Lord of the Rings"
    assert title_case("a tale of two cities") == "A Tale of Two Cities"
    assert title_case("hello world") == "Hello World"
