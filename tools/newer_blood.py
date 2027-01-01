#!/usr/bin/env python3
"""For .github/workflows/blood.yml. `look` says which newer Blood has not been tried yet, `tell` keeps one issue about it."""
import json, os, re, subprocess, sys

REPO, RUN = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_RUN_ID"]
HERE = "%s/%s" % (os.environ.get("GITHUB_SERVER_URL", "https://github.com"), REPO)
BLOOD = "https://github.com/anomalyco/blood"
NUMBER = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+")


def gh(path, how="GET", **what):
    r = subprocess.run(["gh", "api", "-X", how, path] + (["--input", "-"] if what else []),
                       input=json.dumps(what).encode() if what else None, stdout=subprocess.PIPE, check=True)
    return json.loads(r.stdout)


def order(v): return [int(x) for x in v.split(".")]


def ours(): return re.search(r'toolchain: "([^"]+)"', open("workspace.blood").read())[1]


def issue():
    """The issue that an earlier run wrote, and which version it is about. Nobody else can write as this author."""
    for i in gh("repos/%s/issues?creator=github-actions%%5Bbot%%5D&state=all&per_page=100" % REPO):
        m = re.match(r"<!-- newer Blood: ([0-9.]+) -->", i["body"] or "")
        if m and "pull_request" not in i: return i, m[1]
    return None, ""


def look():
    asked, mine = os.environ.get("VERSION", ""), ours()
    new = asked or gh("repos/anomalyco/blood/releases/latest")["tag_name"].removeprefix("v")
    if not NUMBER.fullmatch(new): sys.exit("not a version: %r" % new)
    i, tried = issue()
    out = {"version": "", "there": ""}
    if order(new) <= order(mine) and not asked:
        print("Blood %s is the newest, or newer than that" % mine)
        if i and i["state"] == "open": out["there"] = mine
    elif new == tried and not asked: print("Blood %s has been tried: %s" % (new, i["html_url"]))
    else:
        print("Blood %s: to be tried. We have %s" % (new, mine))
        out["version"] = new
    with open(os.environ["GITHUB_OUTPUT"], "a") as f:
        for k, v in out.items(): f.write("%s=%s\n" % (k, v))


PLACES = [("Linux", r"tests / (build|tests \()"), ("Linux on ARM", r"tests / elsewhere \(ubuntu"), ("Mac", r"tests / elsewhere \(macos"), ("Windows", r"windows / ")]


def result(jobs):
    """What to say of a place, and how it went."""
    bad = [j for j in jobs if j["conclusion"] == "failure"]
    if bad: return "**does not pass:** " + ", ".join("[%s](%s)" % (re.sub(r"^\w+ / ", "", j["name"]), j["html_url"]) for j in bad), "does not pass all tests"
    if not jobs or any(j["conclusion"] != "success" for j in jobs): return "not tried to the end", "could not be tried everywhere"
    return "builds, and all tests pass", "passes all tests"


def tell():
    new, mine = os.environ.get("VERSION", ""), ours()
    i, _ = issue()
    if not new:
        if i: gh("repos/%s/issues/%d" % (REPO, i["number"]), "PATCH", state="closed", state_reason="completed")
        return
    jobs, page = [], 1
    while True:
        got = gh("repos/%s/actions/runs/%s/jobs?per_page=100&page=%d" % (REPO, RUN, page))["jobs"]
        jobs += got
        page += 1
        if len(got) < 100: break
    jobs = [j for j in jobs if j["conclusion"] != "skipped"]
    rows = [(name, *result([j for j in jobs if re.match(way, j["name"])])) for name, way in PLACES]
    title = "Blood %s is out: BloodKV %s with it" % (new, min((how for _, _, how in rows), key=["does not pass all tests", "could not be tried everywhere", "passes all tests"].index))
    body = "\n".join(["<!-- newer Blood: %s -->" % new,
                      "BloodKV is built with Blood %s. This is how it does with [%s](%s/releases/tag/v%s):" % (mine, new, BLOOD, new), "",
                      "| | |", "|---|---|", *("| %s | %s |" % (a, b) for a, b, _ in rows), "",
                      "[The whole run](%s/actions/runs/%s) · [What has changed in Blood](%s/compare/v%s...v%s)" % (HERE, RUN, BLOOD, mine, new), "",
                      "Nothing has been changed here. Passing is not enough to move: read first what has changed, as the same call can do something else "
                      "without the compiler saying so. Then it is the number in `workspace.blood`, `blood pkg update`, and the tests.", "",
                      "This issue is kept up to date every night, and closes when `main` has the newest version."])
    if i: gh("repos/%s/issues/%d" % (REPO, i["number"]), "PATCH", title=title, body=body, state="open")
    else: gh("repos/%s/issues" % REPO, "POST", title=title, body=body, labels=["enhancement"])
    print(title)


{"look": look, "tell": tell}[sys.argv[1]]()
