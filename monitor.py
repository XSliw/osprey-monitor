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
SEND_EXISTING = os.environ.get("SEND_EXISTING", "").lower() in ("1", "true", "yes")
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
    explicit = [int(n) for n in EXPLICIT_LITERS_RE.findall(text) if 40 <= int(n) <= 120]
    if explicit:
        return max(explicit)
    near = [int(n) for n in AETHER_VOL_RE.findall(text) if 40 <= int(n) <= 120]
    if near:
        return max(near)
    if not allow_bare:
        return None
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


def _fetch_html(opener, url):
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    with opener.open(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def _extract_olx_state(page_html):
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*"((?:[^"\\]|\\.)*)"', page_html)
    if not m:
        raise RuntimeError("OLX __PRERENDERED_STATE__ not found in HTML")
    return json.loads(json.loads('"' + m.group(1) + '"'))


def parse_olx_html(page_html):
    state = _extract_olx_state(page_html)
    listing = state.get("listing") or {}
    ads = (listing.get("listing") or {}).get("ads") or listing.get("ads") or []
    out, ids = [], set()
    for o in ads:
        oid = o.get("id")
        if not oid or oid in ids:
            continue
        ids.add(oid)
        price = None
        pr = o.get("price") or {}
        reg = pr.get("regularPrice") or {}
        if reg.get("value") is not None:
            try:
                price = float(reg["value"])
            except (TypeError, ValueError):
                price = None
        param_bits = []
        for p in o.get("params") or []:
            val = p.get("normalizedValue") or p.get("value")
            if isinstance(val, str) and val:
                param_bits.append(f"{p.get('name', '')}: {val}".strip(": "))
        raw_desc = o.get("description") or ""
        desc = html.unescape(re.sub(r"<[^>]+>", " ", raw_desc))
        if param_bits:
            desc = f"{' | '.join(param_bits)} {desc}".strip()
        loc = o.get("location") or {}
        city = loc.get("cityName") or (loc.get("city") or {}).get("name") or ""
        url = o.get("url") or ""
        if url.startswith("/"):
            url = "https://www.olx.pl" + url
        out.append({
            "id": f"olx:{oid}",
            "site": "OLX",
            "title": html.unescape(o.get("title") or ""),
            "desc": desc,
            "price": price,
            "url": url,
            "where": city,
        })
    return out


def olx():
    op = urllib.request.build_opener()
    out, seen_ids = [], set()
    for q in QUERIES:
        slug = re.sub(r"\s+", "-", q.strip())
        url = f"https://www.olx.pl/oferty/q-{urllib.parse.quote(slug)}/?search%5Border%5D=created_at:desc"
        for it in parse_olx_html(_fetch_html(op, url)):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
    return out


def _normalize_vinted_size(size_title):
    s = (size_title or "").strip()
    if re.fullmatch(r"(?:xs|s|m|l|xl|s\s*[/\-]\s*m|l\s*[/\-]\s*xl|xs\s*[/\-]\s*s)", s, re.I):
        return f"size: {s}"
    return s


def parse_vinted_html(page_html):
    """Extract productItem JSON objects from Vinted Next.js RSC stream."""
    chunks = []
    for m in re.finditer(r'self\.__next_f\.push\(\[\s*\d+\s*,\s*("(?:[^"\\]|\\.)*")\s*\]\)', page_html):
        try:
            chunks.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    rsc = "".join(chunks)
    dec = json.JSONDecoder()
    out, ids = [], set()
    for m in re.finditer(r'"productItem"\s*:\s*\{', rsc):
        obj_start = m.end() - 1
        try:
            item, _ = dec.raw_decode(rsc, obj_start)
        except json.JSONDecodeError:
            continue
        iid = item.get("id")
        if not iid or iid in ids:
            continue
        ids.add(iid)
        pr = item.get("price") or item.get("totalItemPrice")
        price = None
        try:
            if isinstance(pr, dict) and pr.get("amount") is not None:
                price = float(pr["amount"])
            elif pr is not None:
                price = float(pr)
        except (TypeError, ValueError):
            price = None
        item_url = item.get("url") or f"/items/{iid}"
        if item_url.startswith("/"):
            item_url = "https://www.vinted.pl" + item_url
        size_raw = item.get("sizeTitle") or item.get("size_title") or ""
        if isinstance(size_raw, dict):
            size_raw = size_raw.get("title") or ""
        size_str = _normalize_vinted_size(str(size_raw))
        desc_parts = [
            size_str,
            str(item.get("status") or ""),
            str(item.get("description") or ""),
        ]
        out.append({
            "id": f"vinted:{iid}",
            "site": "Vinted",
            "title": str(item.get("title") or ""),
            "desc": " ".join(p for p in desc_parts if p).strip(),
            "price": price,
            "url": item_url,
            "where": "",
        })
    if not out:
        raise RuntimeError("Vinted SSR HTML parsed 0 productItem objects")
    return out


def vinted():
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    out, seen_ids = [], set()
    for q in QUERIES:
        url = "https://www.vinted.pl/catalog?" + urllib.parse.urlencode(
            {"search_text": q, "order": "newest_first"}
        )
        for it in parse_vinted_html(_fetch_html(op, url)):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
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


def send(text, retries=3):
    if DRY_RUN:
        print("[DRY_RUN] Telegram message:\n" + text + "\n---")
        return
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
    data = urllib.parse.urlencode(
        {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": "true"}
    ).encode()
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage", data, timeout=30
            ) as r:
                resp = json.load(r)
                if not resp.get("ok"):
                    raise RuntimeError(f"Telegram API error: {resp}")
                return
        except urllib.error.HTTPError as e:
            body = e.read(500).decode("utf-8", "replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * attempt)
                last_err = RuntimeError(f"Telegram HTTP {e.code}: {body}")
                continue
            raise RuntimeError(f"Telegram HTTP {e.code}: {body}") from e
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * attempt)
                continue
            raise
    if last_err:
        raise last_err


def _format_card(it, m):
    price = f"{it['price']:.0f} zł" if it["price"] else "цена не указана"
    return (
        f"🎒 {it['site']}: {it['title']}\n"
        f"{price} · {m['liters']} л · размер {m['size']}"
        f"{' · ' + it['where'] if it['where'] else ''}\n"
        f"{it['url']}"
    )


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
    matched_items = []
    for it in items:
        is_new = it["id"] not in seen
        if not is_new and not SEND_EXISTING:
            continue
        m = matches(it["title"], it["desc"], it["price"])
        if m:
            matched_items.append((it, m))
        if m and not first_run and not SEND_EXISTING:
            send(_format_card(it, m))
            new += 1
            if not DRY_RUN:
                time.sleep(1)
        seen.add(it["id"])

    if SEND_EXISTING and not DRY_RUN:
        if not matched_items:
            send("📋 Подходящих объявлений Osprey Aether 70+ л сейчас не найдено.")
        else:
            header = f"📋 Все подходящие объявления Osprey Aether 70+ л сейчас ({len(matched_items)} шт.):\n"
            chunk = header
            for idx, (it, m) in enumerate(matched_items, 1):
                entry = f"\n{idx}. " + _format_card(it, m) + "\n"
                if len(chunk) + len(entry) > 3800:
                    send(chunk.strip())
                    time.sleep(1)
                    chunk = entry.lstrip()
                else:
                    chunk += entry
            if chunk.strip():
                send(chunk.strip())
            new = len(matched_items)

    if DRY_RUN:
        print(f"[DRY_RUN] per_site={per_site}, total={len(items)}, matched={len(matched_items)}, errors={errors}")
        for it, m in matched_items:
            pr = f"{it['price']:.0f} zł" if it["price"] else "no price"
            where = f" | {it['where']}" if it["where"] else ""
            print(f"  MATCH [{it['site']}] {it['title']} | {pr} | {m['liters']}L | {m['size']}{where} | {it['url']}")
        if errors and not items:
            sys.exit(1)
        return

    if first_run:
        err_note = f"\n⚠️ Ошибки при проверке: {'; '.join(errors)}" if errors else ""
        send(
            f"✅ Монитор Osprey Aether 70+ л (L/XL) запущен.\n"
            f"Сейчас в выдаче: OLX — {per_site.get('OLX', 0)}, Vinted — {per_site.get('Vinted', 0)} "
            f"(подходят под фильтр: {len(matched_items)}).\n"
            f"Дальше буду присылать только новые объявления.{err_note}"
        )

    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f, indent=2)
    print(f"checked {len(items)} ({per_site}), matched {len(matched_items)}, sent {new}, errors {errors}")
    if errors and not items:
        sys.exit(1)


if __name__ == "__main__":
    main()
