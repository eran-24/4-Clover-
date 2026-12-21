"""Collect Kerala State Lottery results from the official viewer, keep the last 100 draws per lottery,
check the previous 10 suggested numbers against each new result, and create the next 10.
Env: RESULT_PAGES (comma separated list pages), MAX_FETCH (requests per run, default 400)."""
import io, json, os, random, re, sys, time, datetime as dt
from urllib.parse import urljoin
import requests, pdfplumber
from bs4 import BeautifulSoup

OUT = "www/data/results.json"
KEEP = 100
HDR = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36",
       "Accept": "text/html,application/pdf,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-IN,en;q=0.9",
       "Referer": "https://result.keralalotteries.com/"}
SEED_ID = 75464   # DL-81 (09/12/2026) on the official viewer; used if list pages give no ids
DBG = {"n": 0}
PAGES = os.environ.get("RESULT_PAGES", "https://result.keralalotteries.com/,https://statelottery.kerala.gov.in/index.php/lottery-result-view").split(",")
VIEW = "https://result.keralalotteries.com/viewlotisresult.php?drawserial={}"
MAX_FETCH = int(os.environ.get("MAX_FETCH", "400"))
CODES = {"SM": ("Samrudhi", "Sunday"), "BT": ("Bhagyathara", "Monday"), "SS": ("Sthree Sakthi", "Tuesday"),
         "DL": ("Dhanalekshmi", "Wednesday"), "KN": ("Karunya Plus", "Thursday"),
         "SK": ("Suvarna Keralam", "Friday"), "KR": ("Karunya", "Saturday")}
ORDER = "123456789C?"
WORDS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6", "seventh": "7", "eighth": "8", "ninth": "9"}
PRIZE = re.compile(r"\b(?:(\d)\s*(?:st|nd|rd|th)|(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth))\s+prize", re.I)
CONS = re.compile(r"\bcons(?:olation)?\.?\s+prize", re.I)
AMT = re.compile(r"(?:₹|\brs\b\.?)\s*:?\s*[\d,]+(?:/-)?(?:\s*(?:cr|crore|lakh))?", re.I)
END = re.compile(r"result yesterday|must verify", re.I)
SEP = re.compile(r"[|·•,]")
ART_RE = re.compile(r"/news/kerala/\d{4}/\d{2}/\d{2}/[\w\-]*lottery-results?[\w\-]*\.html")
TOPIC = "https://www.onmanorama.com/topic/general-topics/78/kerala-lottery-results.html"
SEED_ARTICLE = "https://www.onmanorama.com/news/kerala/2026/12/10/karunya-plus-kn-653-lottery-results-kerala-1-crore-first-prize-list-winners-live.html"

def get(url, tries=2, timeout=(10, 40)):
    time.sleep(0.3)
    err = None
    for k in range(tries):
        try:
            r = requests.get(url, headers=HDR, timeout=timeout); r.raise_for_status(); return r
        except Exception as e:
            err = e; time.sleep(1.5 * (k + 1))
    raise err

def unpack(d):
    d.setdefault("lotteries", {})
    for c, (n, day) in CODES.items(): d["lotteries"].setdefault(c, {"name": n, "day": day, "draws": []})
    for v in d["lotteries"].values():
        for x in v["draws"]:
            if isinstance(x.get("nums"), str): x["nums"] = x["nums"].split()
            t = x.get("tiers") or {}
            x["tiers"] = {k: (s.split() if isinstance(s, str) else s) for k, s in t.items()}
    d.setdefault("pred", {}); d.setdefault("hist", {})
    return d

def pack(d):
    o = json.loads(json.dumps(d))
    for v in o["lotteries"].values():
        for x in v["draws"]:
            x["tiers"] = {k: " ".join(s) for k, s in x["tiers"].items()}
    return o

def load():
    try:
        with open(OUT, encoding="utf-8") as f: return unpack(json.load(f))
    except Exception:
        return unpack({})

def to_text(content):
    if content[:4] == b"%PDF":
        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    return BeautifulSoup(content, "html.parser").get_text("\n")

def parse(text):
    m = re.search(r"LOTTERY\s*NO\.?\s*([A-Z]{2})\s*[-–]?\s*(\d+)", text, re.I) or re.search(r"\b(SM|BT|SS|DL|KN|SK|KR)\s*-\s*(\d+)\b", text)
    if not m or m.group(1).upper() not in CODES: return None
    code, no = m.group(1).upper(), int(m.group(2))
    d = re.search(r"held\s+on[:\-\s]*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text, re.I) or re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text)
    try: date = dt.date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat() if d else None
    except ValueError: date = None
    tiers, cur = {}, None
    for line in text.splitlines():
        line = line.strip()
        if not line: continue
        if END.search(line): cur = None; continue
        p = PRIZE.search(line); heading = False
        if p: cur, heading = p.group(1) or WORDS[p.group(2).lower()], True
        elif CONS.search(line): cur, heading = "C", True
        nums = {x[-4:] for x in re.findall(r"\b[A-Z]{2}\s?(\d{6})\b", line)}
        body = line
        if heading:
            body = AMT.sub(" ", line)
            body = PRIZE.sub(" ", body) if p else CONS.sub(" ", body)
            body = re.sub(r"[-–:*]", " ", body)
        clean = SEP.sub(" ", body).strip()
        if clean and re.fullmatch(r"[\d\s]+", clean):
            nums |= {x[-4:] for x in clean.split() if len(x) in (4, 6)}
        if nums and cur: tiers.setdefault(cur, set()).update(nums)
    return code, no, date, {k: sorted(v) for k, v in tiers.items()}

def article(url):
    soup = BeautifulSoup(get(url).text, "html.parser")
    res, prev = parse(soup.get_text("\n")), None
    for a in soup.find_all("a", href=True):
        if ART_RE.search(a["href"]) and "yesterday" in a.parent.get_text(" ").lower():
            prev = urljoin(url, a["href"]); break
    return res, prev

def ids_from_pages():
    ids = set()
    for u in PAGES:
        try: html = get(u.strip()).text
        except Exception as e: print("PAGE FAILED", u, repr(e)); continue
        found = {int(x) for x in re.findall(r"drawserial=(\d+)", html)}
        print("PAGE OK", u, "chars", len(html), "ids", len(found), "|", html[:120].replace("\n", " "))
        ids |= found
    print("ids on list pages:", len(ids), (min(ids), max(ids)) if ids else "")
    return ids

def fetch_draw(i):
    try:
        r = get(VIEW.format(i)); text = to_text(r.content); res = parse(text)
        if DBG["n"] < 6:
            DBG["n"] += 1
            print("FETCH", i, r.status_code, r.headers.get("content-type"), len(r.content), "parsed:", bool(res), "|", text[:100].replace("\n", " "))
        return res
    except Exception as e:
        if DBG["n"] < 6: DBG["n"] += 1; print("FETCH FAILED", i, repr(e))
        return None

def news_source(data, add, budget):
    done = set(data.get("urls", [])); shown = 0
    try:
        html = get(TOPIC).text
        new = sorted({urljoin(TOPIC, x) for x in ART_RE.findall(html)}, reverse=True)[:25]
        print("TOPIC OK", len(html), "articles:", len(new))
    except Exception as e:
        new = []; print("TOPIC FAILED", repr(e))
    for u in new:
        if u in done: continue
        try: res, _ = article(u)
        except Exception as e: print("ARTICLE FAILED", u, repr(e)); continue
        add(res); done.add(u); budget -= 1
    cur = data.get("chain", SEED_ARTICLE)   # walk back day by day through the "result yesterday" links
    while budget > 0 and cur and any(len(v["draws"]) < KEEP for v in data["lotteries"].values()):
        budget -= 1
        try: res, prev = article(cur)
        except Exception as e: print("ARTICLE FAILED", cur, repr(e)); break
        if shown < 5:
            shown += 1; print("ARTICLE", cur[-70:], res[:3] if res else None, {k: len(v) for k, v in res[3].items()} if res else "")
        add(res); done.add(cur); cur = prev; data["chain"] = prev or ""
    data["urls"] = sorted(done)[-400:]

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
    data = load()
    have = {(c, d["no"]) for c, v in data["lotteries"].items() for d in v["draws"]}
    added = 0
    def add(res):
        nonlocal added
        if not res: return False
        code, no, date, tiers = res
        if (code, no) in have: return True
        nums = sorted({n for v in tiers.values() for n in v})
        if len(nums) < 50: print("warning: few numbers parsed", code, no, len(nums))
        data["lotteries"][code]["draws"].append({"no": no, "date": date, "nums": nums, "tiers": tiers})
        have.add((code, no)); added += 1; return True

    page_ids = ids_from_pages()
    top = max([data.get("max_id", 0)] + list(page_ids)) if page_ids else 0
    for i in sorted(page_ids, reverse=True)[:60]:
        add(fetch_draw(i))
    budget, miss = MAX_FETCH, 0
    if top:  # official site reachable: new draws published after the newest id we know
        for i in range(top + 1, top + 61):
            budget -= 1
            if add(fetch_draw(i)): top = i; miss = 0
            else:
                miss += 1
                if miss >= 25: break
        data["max_id"] = top
        low = data.get("low_id", top)     # backfill older draws until every lottery has KEEP draws
        miss = 0
        while budget > 0 and low > 1 and any(len(v["draws"]) < KEEP for v in data["lotteries"].values()) and miss < 80:
            budget -= 1
            if add(fetch_draw(low)): miss = 0
            else: miss += 1
            low -= 1
        data["low_id"] = low
    else:
        print("Official site not reachable from this server; using Onmanorama result pages (copied from the official results).")
    if any(len(v["draws"]) < KEEP for v in data["lotteries"].values()) or not page_ids:
        news_source(data, add, budget)
    for code, v in data["lotteries"].items():
        v["draws"].sort(key=lambda d: d["no"], reverse=True); v["draws"] = v["draws"][:KEEP]
        ds = v["draws"]
        if not ds: continue
        p = data["pred"].get(code)
        if p:
            hit = next((d for d in ds if d["no"] == p["no"]), None)
            if hit:
                h = data["hist"].setdefault(code, [])
                h.insert(0, {"no": hit["no"], "date": hit.get("date"), "nums": grade(p["nums"], hit)}); del h[52:]
        if not p or p["no"] <= ds[0]["no"]:
            data["pred"][code] = make_pred(code, ds)
    data["updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f: json.dump(pack(data), f, separators=(",", ":"))
    print("added", added, {c: len(v["draws"]) for c, v in data["lotteries"].items()}, "ids", data.get("low_id"), data.get("max_id"))
    if not any(v["draws"] for v in data["lotteries"].values()):
        print("No results collected. Open the log above: check which page failed.")

if __name__ == "__main__":
    main()
