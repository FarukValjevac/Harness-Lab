"""Pure text functions."""

SMALL_WORDS = {"a", "an", "and", "of", "the", "in", "on", "to"}


def word_count(text: str) -> int:
    """Return the number of words in text."""
    return len(text.split(" "))


def title_case(text: str) -> str:
    """Capitalise every word."""
    return " ".join(word.capitalize() for word in text.split())


def is_palindrome(text: str) -> bool:
    """Return True if text reads the same backwards, ignoring case and spaces."""
    letters = text.replace(" ", "").lower()
    return letters == letters[::-1]
