#!/usr/bin/env python3
"""Read a clone of github.com/bertdobbelaere/bertdobbelaere.github.io into data/wom_table.json
and check every certificate published there with check_wom.py.
usage: import_table.py <clone directory>"""
import html, json, os, re, subprocess, sys
from check_wom import check
root = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
NMAX = int(os.environ.get("NMAX", 20))


def rows(page):
    s = open(os.path.join(root, "WOM", page), encoding="utf8", errors="replace").read()
    s = re.sub(r"<sup>\s*", "^", s)
    section = ""
    for m in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>|<tr[^>]*>(.*?)</tr>|(List of [^<:]*):", s, re.S):
        if m.group(2) is None:
            section = re.sub(r"<[^>]+>", "", m.group(1) or m.group(3)).strip()
            continue
        cells = re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)
        yield section, [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells], re.findall(r'href="([^"#]+)"', m.group(2))


def value(x):
    x = x.replace(" ", "")
    b = x.split("^")
    return int(b[0]) ** int(b[1]) if len(b) == 2 else int(x)


def pattern_sets(text):
    writes = []
    for line in text.splitlines():
        if line.startswith("Write"):
            writes.append([])
        elif re.match(r"\s*\d+\s+[01]", line) and writes:
            writes[-1].append([int(w, 2) for w in line.split()[1:]])
    return writes


out = []
for page in ("WOM2_catalogue.html", "MultiWOM.html"):
    n = None
    for section, c, links in rows(page):
        if len(c) < 5:          # header rows
            continue
        try:
            if len(c) == (6 if page.startswith("WOM2") else 5):
                c = [""] + c             # the length cell spans several rows
            if c[0]:
                n = int(c[0])
            if page.startswith("WOM2"):
                sizes = [value(c[1]), value(c[2])]
                comment, code = c[5], c[6]
            else:
                sizes = [value(v) for v in c[1].split(",")]
                comment, code = c[4], c[5]
        except (ValueError, IndexError):
            continue
        out.append(dict(section=section, n=n, sizes=sizes, comment=comment, code=code, links=links))

tested = passed = 0
for e in out:
    cert = None
    n = e["n"]
    m = re.search(r"\[(\d+)x(\d+)\]:\s*\[([0-9A-F\s]+)\]", e["code"])
    files = [l for l in e["links"] if l.endswith(".txt") and os.path.exists(os.path.join(root, "WOM", l))]
    if m:
        e["matrix"] = [int(x, 16) for x in m.group(3).split()]
        e["r"] = int(m.group(1))
        if n <= NMAX and n - e["r"] <= 13:
            known = "unknown" not in e["section"]
            if known:
                cert = dict(kind="known", n=n, sizes=e["sizes"], matrix=e["matrix"], r=e["r"])
    elif files:
        text = open(os.path.join(root, "WOM", files[0])).read()
        if "Write 1" in text:
            w = pattern_sets(text)
            cert = dict(kind="known", n=n, sizes=e["sizes"], writes=w)
        elif n <= 13:
            nums = [int(x) for x in re.findall(r"\d+", re.sub(r"^#.*$", "", text, flags=re.M))]
            if len(nums) == 2 ** n:
                cert = dict(kind="unknown", n=n, sizes=e["sizes"], map=nums)
    if cert:
        tested += 1
        ok, why = check(cert)
        passed += ok
        e["checked"] = ok
        if not ok:
            print("DOES NOT CHECK", e["section"][:40], n, e["sizes"], why, files)
    e.pop("code")
commit = subprocess.run(["git", "-C", root, "log", "-1", "--format=%H %cI"], capture_output=True, text=True).stdout.strip()
json.dump(dict(source="https://github.com/bertdobbelaere/bertdobbelaere.github.io (WOM/)", commit=commit, entries=out),
          open(os.path.join(here, "../data/wom_table.json"), "w"), indent=0)
print(len(out), "entries;", tested, "published certificates tested,", passed, "pass")
