#!/usr/bin/env python3
"""A search that forgives typing errors, with filters. Needs nothing but Python: it talks HTTP to BloodKV.

    python3 examples/search.py "choclate cake"
    python3 examples/search.py "spicy noodles" --under 20

To search by meaning instead of spelling, have `embed` ask a language model. The rest stays as it is.
"""
import argparse, json, math, os, urllib.error, urllib.request, zlib

RECIPES = [
    ("Chocolate cake with cherries", 75), ("Lemon cheesecake, no baking", 40), ("Carrot cake", 60), ("Spicy peanut noodles", 15),
    ("Noodle soup with chicken", 50), ("Tomato soup", 25), ("Tomato and mozzarella salad", 10), ("Potato salad", 35),
    ("Pancakes with blueberries", 20), ("Mushroom risotto", 45), ("Lentil curry with coconut", 30), ("Spicy bean chili", 55),
    ("Omelette with herbs", 10), ("Vegetable lasagne", 90), ("Onion soup with cheese toast", 65), ("Apple pie", 80),
]
SIZE = 512


def kv(*command):
    at, token = os.environ.get("BLOODKV", "http://localhost:6379"), os.environ.get("BLOODKV_TOKEN")
    ask = urllib.request.Request(at, json.dumps([str(x) for x in command]).encode(), {"Authorization": "Bearer " + token} if token else {})
    try: return json.load(urllib.request.urlopen(ask))["result"]
    except urllib.error.HTTPError as e: raise SystemExit(json.load(e)["error"])


def embed(text):
    """A list of numbers, alike for texts that share many groups of three letters."""
    v = [0.0] * SIZE
    for word in text.lower().replace(",", "").split():
        word = f"  {word} "
        for i in range(len(word) - 2): v[zlib.crc32(word[i:i + 3].encode()) % SIZE] += 1
    size = math.sqrt(sum(x * x for x in v)) or 1
    return [round(x / size, 4) for x in v]


def main():
    ask = argparse.ArgumentParser(description="Finds a recipe.")
    ask.add_argument("words"); ask.add_argument("--under", type=int, metavar="MINUTES", default=1000)
    want = ask.parse_args()
    if not kv("EXISTS", "recipes"):
        for name, minutes in RECIPES: kv("VADD", "recipes", "VALUES", SIZE, *embed(name), name, "SETATTR", json.dumps({"minutes": minutes}))
    found = kv("VSIM", "recipes", "VALUES", SIZE, *embed(want.words), "WITHSCORES", "COUNT", 4, "FILTER", f".minutes < {want.under}")
    if not found: print("Nothing takes less than that.")
    for name, score in zip(found[::2], found[1::2]):
        alike = float(score) * 2 - 1  # from 0 for nothing in common to 1 for the same
        if alike < 0.05: break
        minutes = json.loads(kv("VGETATTR", "recipes", name))["minutes"]
        print(f"{'█' * round(alike * 20):20} {name}, {minutes} minutes")


if __name__ == "__main__": main()
