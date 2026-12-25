"""Hypothesis draws the same examples in every run, so a test never passes or fails by chance."""

from hypothesis import settings

settings.register_profile("repeatable", derandomize=True, deadline=None, max_examples=200)
settings.load_profile("repeatable")
