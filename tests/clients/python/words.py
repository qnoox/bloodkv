"""Vectors without a model: how often each of a few words is in a text."""
WORDS = ["red", "green", "apple", "pear", "sea", "boat"]


def vector(text): return [text.lower().count(w) + 0.01 for w in WORDS]
