from textkit.core import slugify


def test_hidden_slugify() -> None:
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("  Harness -- Engineering 101 ") == "harness-engineering-101"
    assert slugify("---") == ""
