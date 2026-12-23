"""Collect Kerala State Lottery results from keralalotteryresult.net (draw-by-draw pages, all 9 prizes),
keep the last 100 draws per lottery, check the previous 10 suggested numbers against each new result,
and create the next 10. Fallback source: Onmanorama result articles.
Env: MAX_FETCH = pages per run (default 120), DELAY = seconds between requests (default 2)."""
import io, json, os, random, re, time, datetime as dt
from urllib.parse import urljoin
import requests, pdfplumber
from bs4 import BeautifulSoup

OUT = "www/data/results.json"
KEEP = 100
MIN_NUMS = 100          # a parsed draw with fewer 4-digit numbers is rejected as a bad parse
HDR = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36",
       "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en-IN,en;q=0.9"}
MAX_FETCH = int(os.environ.get("MAX_FETCH", "120"))   # polite: the site blocks fast crawlers
DELAY = float(os.environ.get("DELAY", "2.0"))
CODES = {"SM": ("Samrudhi", "Sunday"), "BT": ("Bhagyathara", "Monday"), "SS": ("Sthree Sakthi", "Tuesday"),
         "DL": ("Dhanalekshmi", "Wednesday"), "KN": ("Karunya Plus", "Thursday"),
         "SK": ("Suvarna Keralam", "Friday"), "KR": ("Karunya", "Saturday")}
SITE = "https://www.keralalotteryresult.net"
LOT_PAGES = {"BT": SITE + "/p/win-win-lottery-results.html", "SS": SITE + "/p/sthree-sakthi-lottery-results.html",
             "DL": SITE + "/p/sunday-new-fifty-fifty-kerala-lottery.html", "KN": SITE + "/p/karunya-plus-lottery-results.html",
             "SK": SITE + "/p/nirmal-lottery-results_19.html", "KR": SITE + "/p/karunya-lottery-results.html",
             "SM": SITE + "/p/akshaya-lottery-results.html"}
TOPIC = "https://www.onmanorama.com/topic/general-topics/78/kerala-lottery-results.html"
SEED_ARTICLE = "https://www.onmanorama.com/news/kerala/2026/12/10/karunya-plus-kn-653-lottery-results-kerala-1-crore-first-prize-list-winners-live.html"
ART_RE = re.compile(r"/news/kerala/\d{4}/\d{2}/\d{2}/[\w\-]*lottery-results?[\w\-]*\.html")
ORDER = "123456789C?"
WORDS = {"first": "1", "second": "2", "third": "3", "fourth": "4", "fifth": "5", "sixth": "6", "seventh": "7",
         "eighth": "8", "nineth": "9", "ninth": "9"}
HEAD = re.compile(r"\b(?:(\d)\s*(?:st|nd|rd|th)|(first|second|third|fourth|fifth|sixth|seventh|eighth|nineth|ninth))\s*prize|\bcons(?:olation)?\.?\s*prize", re.I)
AMT = re.compile(r"\(\s*[\d.,]+\s*(?:₹|rs\.?)?\s*\)|(?:₹|\brs\b\.?)\s*:?\s*[\d.,]+(?:/-)?(?:\s*(?:cr|crore|lakh))?|[\d.,]+\s*₹", re.I)
AGENCY = re.compile(r"agency\s*no\.?\s*:?\s*[A-Z]*\s*\d+", re.I)
DATE = re.compile(r"\d{1,2}[./\-]\d{1,2}[./\-]\d{2,4}")
RUN = re.compile(r"\b\d{4}(?:[\s,|·•]+\d{4})+\b")
TICKET = re.compile(r"\b[A-Z]{2}\s?(\d{6})\b")
END = re.compile(r"prize winners are advised|must verify|result yesterday|click to enlarge", re.I)

class Blocked(Exception): pass

def get(url, tries=2, timeout=(10, 40)):
    time.sleep(DELAY)
    err = None
    for k in range(tries):
        try:
            r = requests.get(url, headers=HDR, timeout=timeout)
            if r.status_code == 429 or "google.com/sorry" in r.url: raise Blocked(url)
            r.raise_for_status(); return r
        except Blocked: raise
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

def parse(text, hint=None):
    """hint = (code, draw_no, iso_date) when the page address already tells us which draw it is."""
    code = no = date = None
    if hint: code, no, date = hint
    if not code:
        m = re.search(r"LOTTERY\s*NO\.?\s*([A-Z]{2})\s*[-–]?\s*(\d+)", text, re.I) or re.search(r"\b(SM|BT|SS|DL|KN|SK|KR)\s*-?\s*(\d{1,4})\b", text)
        if not m: return None
        code, no = m.group(1).upper(), int(m.group(2))
    if code not in CODES: return None
    if not date:
        d = re.search(r"held\s+on[:\-\s]*(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text, re.I) or re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", text)
        try: date = dt.date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat() if d else None
        except ValueError: date = None
    heads = list(HEAD.finditer(text))
    if not heads: return code, no, date, {}
    e = END.search(text, heads[0].start()); end = e.start() if e else len(text)
    heads = [h for h in heads if h.start() < end]
    tiers = {}
    for i, h in enumerate(heads):
        seg = text[h.end(): heads[i + 1].start() if i + 1 < len(heads) else end]
        tier = h.group(1) or WORDS.get((h.group(2) or "").lower(), "C")
        seg = AMT.sub(" ", seg)
        nums = {x[-4:] for x in TICKET.findall(seg)}
        seg = DATE.sub(" ", AGENCY.sub(" ", TICKET.sub(" ", seg)))
        for r in RUN.findall(seg): nums.update(re.findall(r"\d{4}", r))
        if nums: tiers.setdefault(tier, set()).update(nums)
    return code, no, date, {k: sorted(v) for k, v in tiers.items()}

def krn_links(url):
    """draw links (code, no, date) and yearly chart pages found on a keralalotteryresult.net list page"""
    soup = BeautifulSoup(get(url).text, "html.parser"); out, charts = {}, []
    for a in soup.find_all("a", href=True):
        href = urljoin(url, a["href"]).split("#")[0]; txt = a.get_text(" ", strip=True)
        if "keralalotteryresult.net" not in href: continue
        if re.search(r"chart", href, re.I) and re.search(r"/20\d\d/\d\d/", href): charts.append(href); continue
        m = re.search(r"\b(SM|BT|SS|DL|KN|SK|KR)\s*-?\s*(\d{1,4})\b", txt)
        if m and re.search(r"result", txt, re.I):
            date, tr = None, a.find_parent("tr")
            dm = re.search(r"(\d{2})-(\d{2})-(\d{4})", tr.get_text(" ") if tr else href)
            if dm:
                try: date = dt.date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1))).isoformat()
                except ValueError: pass
            out[href] = (m.group(1), int(m.group(2)), date)
    return out, charts

def krn_source(data, add, have, budget):
    queues = {}
    for code, url in LOT_PAGES.items():
        have_n = len(data["lotteries"][code]["draws"])
        if have_n >= KEEP: continue
        try: links, charts = krn_links(url)
        except Blocked: print("BLOCKED by Google rate limit; will resume on the next run."); return budget
        except Exception as e: print("LIST FAILED", url, repr(e)); continue
        print("LIST OK", code, "draw links:", len(links), "chart pages:", len(charts))
        for ch in sorted(set(charts), reverse=True)[:3]:      # older years: 2025, 2024, 2023
            if sum(1 for (c, n, _) in links.values() if c == code and (c, n) not in have) >= KEEP - have_n: break
            try: l2, _ = krn_links(ch); links.update(l2); print("CHART OK", ch[-45:], len(l2))
            except Blocked: print("BLOCKED by Google rate limit; will resume on the next run."); return budget
            except Exception as e: print("CHART FAILED", ch, repr(e))
        queues[code] = sorted(((n, u, d) for u, (c, n, d) in links.items() if c == code and (c, n) not in have), reverse=True)
    fails = bad = 0
    while budget > 0 and any(queues.values()):
        for code in list(queues):
            q = queues[code]
            if not q or len(data["lotteries"][code]["draws"]) >= KEEP: queues[code] = []; continue
            n, u, d = q.pop(0); budget -= 1
            try:
                res = parse(BeautifulSoup(get(u).text, "html.parser").get_text("\n"), (code, n, d)); fails = 0
            except Blocked:
                print("BLOCKED by Google rate limit; saved what we have, will resume on the next run."); return budget
            except Exception as e:
                fails += 1; print("DRAW FAILED", u, repr(e))
                if fails >= 5: print("Site not answering, stopping."); return budget
                continue
            if not add(res) and bad < 5: bad += 1; print("REJECTED (bad parse)", code, n, u[-60:])
    return budget

def feed_source(data, add, have):
    """Blogger feed: 100 full posts per request (far fewer requests than one page per draw)."""
    for start in range(1, 1201, 100):
        if all(len(v["draws"]) >= KEEP for v in data["lotteries"].values()): return
        try: j = get(f"{SITE}/feeds/posts/default?alt=json&max-results=100&start-index={start}", tries=1).json()
        except Blocked: print("FEED BLOCKED by Google rate limit"); return
        except Exception as e: print("FEED FAILED", repr(e)); return
        entries = j.get("feed", {}).get("entry", [])
        print("FEED OK start", start, "posts", len(entries))
        if not entries: return
        for en in entries:
            title = en.get("title", {}).get("$t", "")
            m = re.search(r"\b(SM|BT|SS|DL|KN|SK|KR)\s*-?\s*(\d{1,4})\b", title)
            if not m: continue
            code, no = m.group(1), int(m.group(2))
            if (code, no) in have: continue
            link = next((l.get("href", "") for l in en.get("link", []) if l.get("rel") == "alternate"), "")
            dm, date = re.search(r"(\d{2})-(\d{2})-(\d{4})", link), None
            if dm:
                try: date = dt.date(int(dm.group(3)), int(dm.group(2)), int(dm.group(1))).isoformat()
                except ValueError: pass
            html = (en.get("content") or en.get("summary") or {}).get("$t", "")
            add(parse(BeautifulSoup(html, "html.parser").get_text("\n"), (code, no, date)))

def article(url):
    soup = BeautifulSoup(get(url).text, "html.parser")
    res, prev = parse(soup.get_text("\n")), None
    for a in soup.find_all("a", href=True):
        if ART_RE.search(a["href"]) and "yesterday" in a.parent.get_text(" ").lower():
            prev = urljoin(url, a["href"]); break
    return res, prev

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
    cur = data.get("chain") or SEED_ARTICLE
    while budget > 0 and cur and any(len(v["draws"]) < KEEP for v in data["lotteries"].values()):
        budget -= 1
        try: res, prev = article(cur)
        except Exception as e: print("ARTICLE FAILED", cur, repr(e)); break
        if shown < 3: shown += 1; print("ARTICLE", cur[-60:], res[:3] if res else None)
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
        if len(nums) < MIN_NUMS: return False
        data["lotteries"][code]["draws"].append({"no": no, "date": date, "nums": nums, "tiers": tiers})
        have.add((code, no)); added += 1; return True

    feed_source(data, add, have)
    print("after feed: added", added)
    budget = krn_source(data, add, have, MAX_FETCH)
    if any(len(v["draws"]) < KEEP for v in data["lotteries"].values()) and added == 0:
        print("keralalotteryresult.net gave nothing; trying Onmanorama.")
        news_source(data, add, max(budget, 150))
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
    print("added", added, {c: len(v["draws"]) for c, v in data["lotteries"].items()})
    if not any(v["draws"] for v in data["lotteries"].values()):
        print("No results collected. Check the LIST/DRAW lines above.")

if __name__ == "__main__":
    main()
