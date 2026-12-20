"""Collect Kerala State Lottery results, keep the last 100 draws per lottery,
grade the previous 10 suggested numbers against each new result, and create the next 10.
Env: RESULT_PAGES = comma separated start URLs (default: official site home)."""
import io, json, os, random, re, sys, datetime as dt
from urllib.parse import urljoin, urlparse
import requests, pdfplumber
from bs4 import BeautifulSoup

OUT = "www/data/results.json"
KEEP = 100
HDR = {"User-Agent": "Mozilla/5.0 (compatible; 4CloverCollector/1.0)"}
START = os.environ.get("RESULT_PAGES", "https://statelottery.kerala.gov.in/").split(",")
CODES = {"SM": ("Samrudhi", "Sunday"), "BT": ("Bhagyathara", "Monday"), "SS": ("Sthree Sakthi", "Tuesday"),
         "DL": ("Dhanalekshmi", "Wednesday"), "KN": ("Karunya Plus", "Thursday"),
         "SK": ("Suvarna Keralam", "Friday"), "KR": ("Karunya", "Saturday")}
ORDER = "1234567C?"
TIER = re.compile(r"(\d)\s*(?:st|nd|rd|th)\s+prize", re.I)

def get(url):
    r = requests.get(url, headers=HDR, timeout=60); r.raise_for_status(); return r

def load():
    try:
        with open(OUT, encoding="utf-8") as f: d = json.load(f)
    except Exception:
        d = {}
    d.setdefault("lotteries", {})
    for c, (n, day) in CODES.items():
        d["lotteries"].setdefault(c, {"name": n, "day": day, "draws": []})
    d.setdefault("pdfs", []); d.setdefault("pred", {}); d.setdefault("hist", {})
    return d

def crawl():
    host = urlparse(START[0]).netloc
    seen, queue, pdfs = set(), [(u.strip(), 0) for u in START], []
    while queue and len(seen) < 300:
        url, depth = queue.pop(0)
        if url in seen: continue
        seen.add(url)
        try: r = get(url)
        except Exception as e: print("skip", url, e); continue
        if "pdf" in r.headers.get("content-type", "").lower() or url.lower().endswith(".pdf"):
            pdfs.append((url, r.content)); continue
        if depth >= 2: continue
        for a in BeautifulSoup(r.text, "html.parser").find_all("a", href=True):
            link = urljoin(url, a["href"]).split("#")[0]
            if urlparse(link).netloc == host: queue.append((link, depth + 1))
    return pdfs

def parse(content):
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    m = re.search(r"LOTTERY\s*No\.?\s*([A-Z]{2})\s*[-–]?\s*(\d+)", text, re.I)
    if not m or m.group(1).upper() not in CODES: return None
    code, no = m.group(1).upper(), int(m.group(2))
    d = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text)
    date = dt.date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat() if d else None
    tiers, cur = {}, None
    for line in text.splitlines():
        line = line.strip()
        t = TIER.search(line)
        if t: cur = t.group(1)
        elif re.search(r"cons", line, re.I) and "prize" in line.lower(): cur = "C"
        add = {x[-4:] for x in re.findall(r"\b[A-Z]{2}\s?(\d{6})\b", line)}
        if re.fullmatch(r"[\d\s]+", line):
            add |= {t[-4:] for t in line.split() if len(t) in (4, 6)}
        if add: tiers.setdefault(cur or "?", set()).update(add)
    tiers = {k: sorted(v) for k, v in tiers.items()}
    return code, no, date, tiers

def ham(a, b): return sum(x != y for x, y in zip(a, b))

def winners(draw):
    t = draw.get("tiers") or {"?": draw["nums"]}
    return sorted(((k, n) for k, v in t.items() for n in v), key=lambda kn: ORDER.index(kn[0]))

def grade(nums, draw):
    ws, out = winners(draw), []
    for n in nums:
        won = next((k for k, w in ws if w == n), None)
        if won: out.append({"n": n, "st": "won", "tier": won}); continue
        near = next(((k, w) for k, w in ws if ham(n, w) == 1), None)
        if near: out.append({"n": n, "st": "close", "tier": near[0], "near": near[1]}); continue
        out.append({"n": n, "st": "free"})
    return out

def make_pred(code, draws):
    seen = set()
    for d in draws[:KEEP]: seen.update(d["nums"])
    never = [f"{i:04d}" for i in range(10000) if f"{i:04d}" not in seen]
    last = draws[0]; no = last["no"] + 1
    nums = sorted(random.Random(f"{code}-{no}").sample(never, min(10, len(never))))
    date = (dt.date.fromisoformat(last["date"]) + dt.timedelta(days=7)).isoformat() if last.get("date") else None
    return {"no": no, "date": date, "nums": nums}

def main():
    data = load(); done = set(data["pdfs"])
    have = {(c, d["no"]) for c, v in data["lotteries"].items() for d in v["draws"]}
    added = 0
    for url, content in crawl():
        if url in done: continue
        done.add(url)
        try: res = parse(content)
        except Exception as e: print("bad pdf", url, e); continue
        if not res: continue
        code, no, date, tiers = res
        if (code, no) in have: continue
        nums = sorted({n for v in tiers.values() for n in v})
        if len(nums) < 50: print("warning: few numbers parsed", code, no, len(nums))
        data["lotteries"][code]["draws"].append({"no": no, "date": date, "nums": nums, "tiers": tiers})
        have.add((code, no)); added += 1
    for code, v in data["lotteries"].items():
        v["draws"].sort(key=lambda d: d["no"], reverse=True); v["draws"] = v["draws"][:KEEP]
        ds = v["draws"]
        if not ds: continue
        p = data["pred"].get(code)
        if p:
            hit = next((d for d in ds if d["no"] == p["no"]), None)
            if hit:  # the draw we predicted for is out: check every number
                h = data["hist"].setdefault(code, [])
                h.insert(0, {"no": hit["no"], "date": hit.get("date"), "nums": grade(p["nums"], hit)}); del h[52:]
        if not p or p["no"] <= ds[0]["no"]:
            data["pred"][code] = make_pred(code, ds)
    data["pdfs"] = sorted(done)[-3000:]
    data["updated"] = dt.datetime.utcnow().isoformat() + "Z"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f: json.dump(data, f)
    print("added", added, {c: len(v["draws"]) for c, v in data["lotteries"].items()})
    if not any(v["draws"] for v in data["lotteries"].values()):
        print("No results collected. Set RESULT_PAGES to the official results/archive page URL(s).")

main()
