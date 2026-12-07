"""Osprey Aether 70+ L, размер L/XL: Vinted.pl + OLX.pl -> Telegram."""
import html
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

QUERIES = ["osprey aether"]
MIN_LITERS = 70
MAX_PRICE_PLN = None          # например 600; None = без ограничения
ALLOW_UNKNOWN_SIZE = True     # слать объявления, где размер не указан (с пометкой)
SEEN_FILE = "seen.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
FIRECRAWL_KEY = os.environ.get("FIRECRAWL_API_KEY", "").strip()
FIRECRAWL_EVERY_MIN = 120     # Firecrawl не чаще раза в 2 часа, чтобы хватило бесплатных кредитов
FC_STATE = "firecrawl_last.txt"

KNOWN_VOLUMES = {45, 55, 60, 65, 70, 75, 85, 100}

SIZE_LABEL = r"(?:rozmiar|rozm\.?|size|velkost|veľkosť|velikost|gr\.?|größe|размер|р-р)"
SIZE_LXL = re.compile(
    rf"\bl\s*[/\-\\]\s*xl\b|\bl\s+xl\b|\blxl\b|"
    rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:l(?:\s*[/\-]\s*xl)?|xl)\b|"
    rf"\bxl\b",
    re.I,
)
SIZE_OTHER = re.compile(
    rf"\bs\s*[/\-\\]\s*m\b|\bxs\s*[/\-\\]\s*s\b|\bwxs\b|\bwm\b|"
    rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:xs|s|m|s\s*[/\-]\s*m|xs\s*[/\-]\s*s)\b",
    re.I,
)
NON_LITER_UNIT = r"(?:\s*(?:cm|mm|kg|g\b|gr\b|zł|zl|pln|eur|usd|%|h\b|dni|lat|rok|r\.|x\d))"
EXPLICIT_LITERS_RE = re.compile(r"(?<!\d)(\d{2,3})\s*(?:l|л|litr\w*)\b", re.I)
AETHER_VOL_RE = re.compile(
    r"\baether(?:\s+(?:ag|plus|pro|hd))?\s+(\d{2,3})(?!\d)(?!" + NON_LITER_UNIT + r")",
    re.I,
)
BARE_NUM_RE = re.compile(r"(?<!\d)(\d{2,3})(?!\d)(?!" + NON_LITER_UNIT + r")", re.I)


def liters(text, allow_bare=True):
    if not text:
        return None
    # 1. Explicit liter unit (e.g. "70L", "85 l", "70 litrów")
    explicit = [int(n) for n in EXPLICIT_LITERS_RE.findall(text) if 40 <= int(n) <= 120]
    if explicit:
        return max(explicit)
    # 2. Directly attached to "aether" (e.g. "Aether 70", "Aether AG 70", "Aether 70AG", "Aether Plus 100")
    near = [int(n) for n in AETHER_VOL_RE.findall(text) if 40 <= int(n) <= 120]
    if near:
        return max(near)
    if not allow_bare:
        return None
    # 3. Bare number in title (excluding cm/kg/zł/etc.)
    bare = [int(n) for n in BARE_NUM_RE.findall(text) if 40 <= int(n) <= 120]
    if not bare:
        return None
    known = [n for n in bare if n in KNOWN_VOLUMES]
    return max(known) if known else max(bare)


def size_of(text):
    if not text:
        return None
    if SIZE_LXL.search(text):
        return "L/XL"
    if SIZE_OTHER.search(text):
        return "other"
    return None


def matches(title, desc, price):
    text = f"{title} {desc}"
    low = text.lower()
    if "aether" not in low or re.search(r"\bariel\b", low):
        return None
    vol = liters(title, allow_bare=True) or liters(desc, allow_bare=False)
    if vol is None or vol < MIN_LITERS:
        return None
    sz = size_of(text)
    if sz == "other" or (sz is None and not ALLOW_UNKNOWN_SIZE):
        return None
    if MAX_PRICE_PLN and price and price > MAX_PRICE_PLN:
        return None
    return {"liters": vol, "size": sz or "не указан"}


def get_json(opener, url, extra_headers=None):
    headers = {
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    if extra_headers:
        headers.update(extra_headers)
    with opener.open(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return json.load(r)


def olx():
    op = urllib.request.build_opener()
    out = []
    for q in QUERIES:
        url = "https://www.olx.pl/api/v1/offers/?" + urllib.parse.urlencode(
            {"offset": 0, "limit": 50, "query": q, "sort_by": "created_at:desc"}
        )
        for o in get_json(op, url).get("data", []):
            price = None
            for p in o.get("params", []):
                if p.get("key") == "price":
                    val = (p.get("value") or {}).get("value")
                    if val is not None:
                        try:
                            price = float(val)
                        except (TypeError, ValueError):
                            price = None
            desc = html.unescape(re.sub(r"<[^>]+>", " ", o.get("description") or ""))
            city = ((o.get("location") or {}).get("city") or {}).get("name", "")
            out.append({
                "id": f"olx:{o['id']}",
                "site": "OLX",
                "title": html.unescape(o.get("title") or ""),
                "desc": desc,
                "price": price,
                "url": o.get("url") or "",
                "where": city,
            })
    return out


def _normalize_vinted_size(size_title):
    s = (size_title or "").strip()
    if re.fullmatch(r"(?:xs|s|m|l|xl|s\s*[/\-]\s*m|l\s*[/\-]\s*xl|xs\s*[/\-]\s*s)", s, re.I):
        return f"size: {s}"
    return s


def vinted():
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [
        ("User-Agent", UA),
        ("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"),
        ("Accept-Language", "pl-PL,pl;q=0.9,en;q=0.8"),
    ]
    op.open("https://www.vinted.pl/", timeout=30).read()  # получаем сессионную куку
    out = []
    for q in QUERIES:
        url = "https://www.vinted.pl/api/v2/catalog/items?" + urllib.parse.urlencode(
            {"search_text": q, "per_page": 96, "order": "newest_first"}
        )
        referer = "https://www.vinted.pl/catalog?" + urllib.parse.urlencode({"search_text": q})
        for i in get_json(op, url, {"Referer": referer}).get("items", []):
            pr = i.get("price")
            price = None
            try:
                if isinstance(pr, dict) and pr.get("amount") is not None:
                    price = float(pr["amount"])
                elif pr is not None:
                    price = float(pr)
            except (TypeError, ValueError):
                price = None
            item_url = i.get("url") or f"/items/{i['id']}"
            if item_url.startswith("/"):
                item_url = "https://www.vinted.pl" + item_url
            size_str = _normalize_vinted_size(i.get("size_title"))
            out.append({
                "id": f"vinted:{i['id']}",
                "site": "Vinted",
                "title": i.get("title") or "",
                "desc": f"{size_str} {i.get('description') or ''}".strip(),
                "price": price,
                "url": item_url,
                "where": "",
            })
    return out


def vinted_firecrawl():
    """Запасной путь: Vinted заблокировал GitHub, читаем страницу поиска через Firecrawl."""
    if not DRY_RUN and os.path.exists(FC_STATE):
        with open(FC_STATE) as f:
            last = float(f.read().strip() or 0)
        if time.time() - last < FIRECRAWL_EVERY_MIN * 60:
            print("Firecrawl: рано, пропускаю")
            return []
    out = []
    for q in QUERIES:
        page = "https://www.vinted.pl/catalog?" + urllib.parse.urlencode(
            {"search_text": q, "order": "newest_first"}
        )
        req = urllib.request.Request(
            "https://api.firecrawl.dev/v1/scrape",
            data=json.dumps({"url": page, "formats": ["markdown"], "onlyMainContent": True}).encode(),
            headers={"Authorization": f"Bearer {FIRECRAWL_KEY}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                md = (json.load(r).get("data") or {}).get("markdown", "")
        except urllib.error.HTTPError as e:
            body = e.read(300).decode("utf-8", "replace")
            raise RuntimeError(f"Firecrawl HTTP {e.code}: {body}") from e
        out += parse_vinted_markdown(md)
    if not DRY_RUN:
        with open(FC_STATE, "w") as f:
            f.write(str(time.time()))
    return out


def parse_vinted_markdown(md):
    matches_list = list(
        re.finditer(r"(?:https://www\.vinted\.pl)?/items/(\d+)(?:-([a-zA-Z0-9\-]+))?", md)
    )
    out, ids = [], set()
    for idx, m in enumerate(matches_list):
        iid, slug = m.group(1), m.group(2) or ""
        if iid in ids:
            continue
        ids.add(iid)
        prev_end = matches_list[idx - 1].end() if idx > 0 else 0
        next_start = matches_list[idx + 1].start() if idx + 1 < len(matches_list) else len(md)
        before = md[max(prev_end, m.start() - 250):m.start()]
        after = md[m.end():min(next_start, m.end() + 450)]
        around = f"{before} {after}"
        pm = re.search(
            r"(?<!\d)(\d{1,3}(?:[ \u00a0]\d{3})+(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?)[ \u00a0]*zł",
            around,
        )
        price = (
            float(pm.group(1).replace(" ", "").replace("\u00a0", "").replace(",", "."))
            if pm else None
        )
        title = slug.replace("-", " ") if slug else f"Vinted #{iid}"
        full_url = f"https://www.vinted.pl/items/{iid}" + (f"-{slug}" if slug else "")
        out.append({
            "id": f"vinted:{iid}",
            "site": "Vinted",
            "title": title,
            "desc": around[:350],
            "price": price,
            "url": full_url,
            "where": "",
        })
    return out


def vinted_any():
    try:
        return vinted()
    except Exception as e:
        if not FIRECRAWL_KEY:
            raise
        print(f"Vinted напрямую не отвечает ({e}), пробую Firecrawl", file=sys.stderr)
        return vinted_firecrawl()


def send(text):
    if DRY_RUN:
        print("[DRY_RUN] Telegram message:\n" + text + "\n---")
        return
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
    data = urllib.parse.urlencode(
        {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": "false"}
    ).encode()
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage", data, timeout=30
        ) as r:
            resp = json.load(r)
            if not resp.get("ok"):
                raise RuntimeError(f"Telegram API error: {resp}")
    except urllib.error.HTTPError as e:
        body = e.read(500).decode("utf-8", "replace")
        raise RuntimeError(f"Telegram HTTP {e.code}: {body}") from e


def main():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE) as f:
            seen = set(json.load(f))
    else:
        seen = set()
    first_run = not seen
    items, errors = [], []
    per_site = {}
    for name, fn in (("OLX", olx), ("Vinted", vinted_any)):
        try:
            fetched = fn()
            per_site[name] = len(fetched)
            items += fetched
        except Exception as e:
            per_site[name] = 0
            errors.append(f"{name}: {e}")
            print(f"{name} failed: {e}", file=sys.stderr)

    new = 0
    matched_count = 0
    for it in items:
        if it["id"] in seen:
            continue
        m = matches(it["title"], it["desc"], it["price"])
        if m:
            matched_count += 1
        if m and not first_run:
            price = f"{it['price']:.0f} zł" if it["price"] else "цена не указана"
            send(
                f"🎒 {it['site']}: {it['title']}\n"
                f"{price} · {m['liters']} л · размер {m['size']}"
                f"{' · ' + it['where'] if it['where'] else ''}\n"
                f"{it['url']}"
            )
            new += 1
            if not DRY_RUN:
                time.sleep(1)
        seen.add(it["id"])

    if DRY_RUN:
        print(f"[DRY_RUN] per_site={per_site}, total={len(items)}, matched={matched_count}, errors={errors}")
        for it in items:
            m = matches(it["title"], it["desc"], it["price"])
            if m:
                pr = f"{it['price']:.0f} zł" if it["price"] else "no price"
                print(f"  MATCH [{it['site']}] {it['title']} | {pr} | {m['liters']}L | {m['size']} | {it['url']}")
        if errors and not items:
            sys.exit(1)
        return

    if first_run:
        err_note = f"\n⚠️ Ошибки при проверке: {'; '.join(errors)}" if errors else ""
        send(
            f"✅ Монитор Osprey Aether 70+ л (L/XL) запущен.\n"
            f"Сейчас в выдаче: OLX — {per_site.get('OLX', 0)}, Vinted — {per_site.get('Vinted', 0)} "
            f"(подходят под фильтр: {matched_count}).\n"
            f"Дальше буду присылать только новые объявления.{err_note}"
        )

    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f, indent=2)
    print(f"checked {len(items)} ({per_site}), matched {matched_count}, sent {new}, errors {errors}")
    if errors and not items:
        sys.exit(1)


def diagnose():
    """Print HTTP status/headers for standard OLX.pl and Vinted.pl URLs."""
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    urls = [
        ("Vinted home", "https://www.vinted.pl/", {"Accept": "text/html,application/xhtml+xml"}),
        ("Vinted catalog HTML", "https://www.vinted.pl/catalog?search_text=osprey+aether&order=newest_first", {"Accept": "text/html,application/xhtml+xml"}),
        ("Vinted api v2", "https://www.vinted.pl/api/v2/catalog/items?search_text=osprey+aether&per_page=10&order=newest_first", {"Accept": "application/json", "Referer": "https://www.vinted.pl/catalog?search_text=osprey+aether"}),
        ("OLX home", "https://www.olx.pl/", {"Accept": "text/html,application/xhtml+xml"}),
        ("OLX search HTML", "https://www.olx.pl/oferty/q-osprey-aether/", {"Accept": "text/html,application/xhtml+xml"}),
        ("OLX api v1", "https://www.olx.pl/api/v1/offers/?offset=0&limit=10&query=osprey+aether", {"Accept": "application/json", "Referer": "https://www.olx.pl/oferty/q-osprey-aether/"}),
    ]
    for label, url, hdrs in urls:
        h = {"User-Agent": UA, "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8", **hdrs}
        req = urllib.request.Request(url, headers=h)
        try:
            with op.open(req, timeout=25) as r:
                raw = r.read()
                txt = raw.decode("utf-8", "replace")
                items_cnt = len(re.findall(r"/items/\d+", txt))
                olx_cnt = len(re.findall(r"/d/oferta/", txt))
                print(f"[DIAG] {label}: HTTP {r.status} len={len(raw)} url={r.geturl()} cookies={[c.name for c in jar]} /items/={items_cnt} /d/oferta/={olx_cnt}")
                if "json" in (r.headers.get("Content-Type") or "").lower():
                    print(f"       json[:250]={txt[:250]!r}")
                elif items_cnt > 0:
                    m = re.search(r"/items/\d+[^\s\"'<>]{0,80}", txt)
                    print(f"       sample_item={m.group(0)!r}")
                elif olx_cnt > 0:
                    m = re.search(r"/d/oferta/[^\s\"'<>]{0,80}", txt)
                    print(f"       sample_olx={m.group(0)!r}")
        except urllib.error.HTTPError as e:
            body = e.read(300).decode("utf-8", "replace")
            srv = e.headers.get("server") or e.headers.get("Server")
            print(f"[DIAG] {label}: HTTP {e.code} server={srv} body[:200]={body[:200]!r}")
        except Exception as e:
            print(f"[DIAG] {label}: ERR {e!r}")


if __name__ == "__main__":
    if os.environ.get("DIAGNOSE") == "1":
        diagnose()
    else:
        main()
