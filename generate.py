#!/usr/bin/env python3
"""한국 증시 주도 테마/주도주/뉴스 리포트 생성기.

실행하면 docs/index.html (최신본)과 docs/archive/날짜-시각.html (보관본)을 만든다.
각 섹션은 독립적으로 실패해도 나머지는 계속 만들어진다.
"""
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

KST = ZoneInfo("Asia/Seoul")
TITLE = "규태의 증시 주도 테마 리포트"
FOOTER = "자동 생성 자료이며 나만 보려고 만든 정보임. 배포 금지."
ROOT = Path(__file__).parent
DOCS = ROOT / "docs"
ARCHIVE = DOCS / "archive"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.5",
    "Referer": "https://finance.naver.com/",
}
DEBUG = []  # 소스별 진단 로그 (리포트 하단에 표시)
NAVER = "https://finance.naver.com"


def get(url, encoding=None):
    r = requests.get(url, headers=HEADERS, timeout=20)
    DEBUG.append(f"GET {url} -> {r.status_code}, {len(r.content)} bytes, final={r.url}")
    r.raise_for_status()
    if encoding:
        r.encoding = encoding
    return r


def snippet(soup, n=200):
    title = txt(soup.title) if soup.title else "(no title)"
    body = txt(soup.body)[:n] if soup.body else ""
    return f"title={title!r} body={body!r}"


def txt(el):
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


# ---------- 데이터 수집 ----------
# 네이버 금융 구 페이지(finance.naver.com/sise)가 신규 사이트(stock.naver.com)로 넘어가서
# JSON API를 우선 사용하고, 실패하면 신규 페이지에 내장된 JSON/호출 주소를 뒤져 보는 방식으로 바꿨다.
M = "https://m.stock.naver.com"
NEW = "https://stock.naver.com"
NAME_KEYS = ("stockName", "itemName", "name")
RATE_KEYS = ("fluctuationsRatio", "fluctuationRate", "changeRate", "fluctuationsRate", "rate")


def jget(url):
    r = requests.get(url, headers={**HEADERS, "Accept": "application/json, text/plain, */*"}, timeout=20)
    DEBUG.append(f"GET {url} -> {r.status_code}, {len(r.content)} bytes")
    r.raise_for_status()
    return r.json()


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def first(d, keys):
    low = {str(k).lower(): v for k, v in d.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, "", [], {}):
            return v
    return None


def fmt_rate(v):
    try:
        f = float(str(v).replace("%", "").replace("+", "").replace(",", "").strip())
    except ValueError:
        return str(v)
    return f"{f:+.2f}%"


def rate_num(v):
    try:
        return float(str(v).replace("%", "").replace("+", "").replace(",", "").strip())
    except ValueError:
        return -999.0


def embedded_json(html_text):
    out = []
    for m in re.finditer(r"<script[^>]*(?:application/json|__NEXT_DATA__)[^>]*>(.*?)</script>", html_text, re.S):
        try:
            out.append(json.loads(m.group(1)))
        except ValueError:
            pass
    return out


def fetch_indices():
    out = []
    for key, name in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        try:
            d = jget(f"{M}/api/index/{key}/basic")
            now = first(d, ["closePrice", "nowValue", "currentPrice"])
            rate = first(d, ["fluctuationsRatio", "fluctuationRate"])
            if now:
                out.append({"name": name, "now": str(now), "change": fmt_rate(rate) if rate is not None else ""})
        except Exception as ex:  # noqa: BLE001
            DEBUG.append(f"index {key} 실패: {type(ex).__name__}: {ex}")
    return out


# 상승률 상위 필터 (바꾸고 싶으면 여기 숫자만 수정)
MIN_TRADING_VALUE_EOK = 50      # 거래대금 최소 (억 원) = 현재가 x 거래량
MIN_VOLUME = 50_000             # 거래량 최소 (주)
FILTER_NOTE = f"거래대금 {MIN_TRADING_VALUE_EOK}억↑ · 거래량 {MIN_VOLUME // 10000}만주↑ · 우선주/스팩/ETF 제외"
PREFERRED = re.compile(r"(\d?우[A-C]?|우\(전환\))$")


def to_num(v):
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return 0.0


# ETF/ETN 브랜드 (이 이름으로 시작하면 제외). 새 브랜드가 보이면 여기에 추가
ETF_BRANDS = re.compile(
    r"^(KODEX|TIGER|ACE|SOL|RISE|PLUS|HANARO|KBSTAR|ARIRANG|KOSEF|TIMEFOLIO|WON|1Q|BNK|DAISHIN343|FOCUS|KIWOOM|KoAct|TREX|UNICORN|ITF|TRUSTON|마이티|히어로즈)(?![A-Za-z])",
    re.I,
)


def is_junk(name):
    return (
        bool(PREFERRED.search(name))
        or "스팩" in name
        or bool(ETF_BRANDS.match(name))
        or "ETN" in name.upper()
        or "레버리지" in name
        or "인버스" in name
    )


def fetch_gainers(market, limit=10):
    d = jget(f"{M}/api/stocks/up/{market}?page=1&pageSize=60")
    rows, raw = [], 0
    for it in walk(d):
        name = first(it, ["stockName", "itemName"])
        price = first(it, ["closePrice", "nowPrice", "currentPrice"])
        rate = first(it, RATE_KEYS)
        if not (name and price and rate is not None):
            continue
        raw += 1
        vol = first(it, ["accumulatedTradingVolume", "tradingVolume", "volume"]) or ""
        p, v = to_num(price), to_num(vol)
        if is_junk(str(name)):
            continue
        if v and p and (v < MIN_VOLUME or p * v < MIN_TRADING_VALUE_EOK * 1e8):
            continue
        code = first(it, ["itemCode", "stockCode", "code"]) or ""
        rows.append({
            "name": str(name),
            "price": str(price),
            "rate": fmt_rate(rate),
            "volume": str(vol),
            "value": f"{p * v / 1e8:,.0f}억" if (p and v) else "",
            "url": f"{NEW}/domestic/stock/{code}" if code else "#",
        })
        if len(rows) >= limit:
            break
    DEBUG.append(f"gainers {market}: 원본 {raw}건 → 필터 후 {len(rows)}건")
    if not rows:
        DEBUG.append(f"gainers {market}: 0건. 응답 키={list(d)[:8] if isinstance(d, dict) else type(d).__name__}")
    return rows


def rate_of(d):
    v = first(d, ["fluctuationsRatio", "fluctuationRate", "changeRate", "groupFluctuationsRatio", "rate"])
    if v is not None:
        return v
    for k, val in d.items():
        kl = str(k).lower()
        if ("ratio" in kl or "rate" in kl or "fluctuation" in kl) and isinstance(val, (str, int, float)) and rate_num(val) > -999:
            return val
    return None


def themes_from_json(obj, limit):
    rows = []
    for d in walk(obj):
        if first(d, ["stockName", "itemName"]):
            continue  # 종목 항목은 제외
        name = first(d, ["themeName", "groupName", "themeNm", "name", "title"])
        rate = rate_of(d)
        if not (name and rate is not None):
            continue
        stocks = []
        for v in d.values():
            if isinstance(v, list):
                for sd in v:
                    if isinstance(sd, dict):
                        n = first(sd, NAME_KEYS)
                        if n and str(n) not in stocks:
                            stocks.append(str(n))
        no = first(d, ["no", "themeNo", "themeId", "groupNo"])
        rows.append({"name": str(name), "rate": fmt_rate(rate), "stocks": stocks[:3], "no": no, "url": f"{NEW}/market/stock/kr/theme"})
    rows.sort(key=lambda r: rate_num(r["rate"]), reverse=True)
    return rows[:limit]


def leaders_from(data, n=3):
    items = []
    for d in walk(data):
        name = first(d, ["stockName", "itemName"])
        rate = rate_of(d)
        if name and rate is not None:
            items.append((rate_num(rate), str(name)))
    items.sort(reverse=True)
    out = []
    for _, nm in items:
        if nm not in out:
            out.append(nm)
    return out[:n]


def enrich_leaders(rows):
    """테마 상세 API를 호출해 테마별 주도주(상승률 상위 3종목)를 채운다."""
    templates = [
        f"{M}/api/stocks/theme/{{no}}?page=1&pageSize=20",
        f"{M}/api/stocks/theme/{{no}}/stocks?page=1&pageSize=20",
        f"{M}/api/theme/{{no}}?page=1&pageSize=20",
    ]
    working = None
    for i, r in enumerate(rows):
        if r.get("no") in (None, ""):
            continue
        for t in ([working] if working else templates):
            try:
                data = jget(t.format(no=r["no"]))
            except Exception as ex:  # noqa: BLE001
                DEBUG.append(f"leaders 실패({t.split('/api')[1][:30]}): {type(ex).__name__}: {ex}")
                continue
            names = leaders_from(data)
            if names:
                r["stocks"], working = names, t
                break
            DEBUG.append(f"leaders: 응답은 왔으나 종목 없음. 샘플={json.dumps(data, ensure_ascii=False)[:500]}")
        if i == 0 and not working:
            return  # 첫 테마에서 맞는 주소를 못 찾으면 나머지는 시도하지 않는다


def fetch_themes(limit=10):
    candidates = [
        f"{M}/api/stocks/theme?page=1&pageSize=50",
        f"{M}/api/themes?page=1&pageSize=50",
        f"{M}/api/stocks/themes?page=1&pageSize=50",
    ]
    for url in candidates:
        try:
            data = jget(url)
            rows = themes_from_json(data, limit)
            if rows:
                try:
                    enrich_leaders(rows)
                except Exception as ex:  # noqa: BLE001
                    DEBUG.append(f"leaders 예외: {type(ex).__name__}: {ex}")
                return rows
            DEBUG.append(f"themes: {url} 응답은 왔지만 테마 항목 없음. 샘플={json.dumps(data, ensure_ascii=False)[:900]}")
        except Exception as ex:  # noqa: BLE001
            DEBUG.append(f"themes 후보 실패: {type(ex).__name__}: {ex}")
    # 폴백: 신규 테마 페이지의 내장 JSON을 탐색하고, 호출 주소 단서를 진단 로그에 남긴다
    r = get(f"{NEW}/market/stock/kr/theme")
    for obj in embedded_json(r.text):
        rows = themes_from_json(obj, limit)
        if rows:
            return rows
    urls = sorted(set(re.findall(r"https?://[^\"'\s<>\\]*api[^\"'\s<>\\]*", r.text)))[:12]
    paths = sorted(set(re.findall(r"[\"'](/api/[^\"'\s<>\\]+)", r.text)))[:12]
    DEBUG.append(f"themes: 내장 JSON {len(embedded_json(r.text))}개, 테마 없음. API 단서 urls={urls} paths={paths}")
    return []


def fetch_news(queries=("특징주", "코스피 코스닥 증시 주도 테마"), per_query=10):
    seen, items = set(), []
    for q in queries:
        url = f"https://news.google.com/rss/search?q={quote(q + ' when:1d')}&hl=ko&gl=KR&ceid=KR:ko"
        root = ET.fromstring(get(url).content)
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            if not title or title in seen:
                continue
            seen.add(title)
            items.append({
                "title": title,
                "link": it.findtext("link") or "#",
                "source": it.findtext("source") or "",
                "date": it.findtext("pubDate") or "",
            })
            if len([i for i in items]) >= per_query * (queries.index(q) + 1):
                break
    return items


def safe(fn, *args):
    try:
        return fn(*args), None
    except Exception as e:  # noqa: BLE001
        print(f"[WARN] {fn.__name__} 실패: {e}", file=sys.stderr)
        DEBUG.append(f"{fn.__name__} 예외: {type(e).__name__}: {e}")
        return [], str(e)


# ---------- HTML ----------
CSS = """
:root{--bg:#f6f7f9;--card:#fff;--text:#1a1d21;--sub:#6b7280;--up:#e5372d;--down:#2563eb;--line:#e5e7eb}
@media(prefers-color-scheme:dark){:root{--bg:#0f1115;--card:#181b21;--text:#e8eaed;--sub:#9aa0a6;--line:#2a2e36}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.5 -apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif}
main{max-width:860px;margin:0 auto;padding:16px}
h1{font-size:20px;margin:8px 0 2px}.meta{color:var(--sub);font-size:13px;margin-bottom:14px}
section{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
h2{font-size:16px;margin:0 0 10px}table{width:100%;border-collapse:collapse;font-size:14px}
td,th{padding:7px 4px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--sub);font-weight:500;font-size:12px}
tr:last-child td{border-bottom:0}.r{text-align:right;white-space:nowrap}.up{color:var(--up)}.down{color:var(--down)}
a{color:inherit;text-decoration:none}a:hover{text-decoration:underline}.chips span{display:inline-block;background:var(--bg);border-radius:999px;padding:1px 8px;margin:1px 3px 1px 0;font-size:12px}
.idx{display:flex;gap:12px;flex-wrap:wrap}.idx div{flex:1;min-width:140px}.idx b{font-size:20px}
ul{margin:0;padding-left:18px}li{margin:5px 0}.src{color:var(--sub);font-size:12px}.err{color:var(--sub)}
footer{color:var(--sub);font-size:12px;margin:18px 0 30px}
"""


def e(s):
    return html.escape(str(s))


def cls(rate):
    r = str(rate).strip()
    return "up" if r.startswith("+") else "down" if r.startswith("-") else ""


def sec(title, body, err):
    if not body and err:
        body = f'<p class="err">데이터를 가져오지 못했습니다. (다음 갱신 때 재시도) </p>'
    elif not body:
        body = '<p class="err">표시할 데이터가 없습니다. (휴장일일 수 있음)</p>'
    return f"<section><h2>{title}</h2>{body}</section>"


def build_html(now, label, idx, themes, gainers, news, errs):
    idx_html = "".join(
        f'<div><span class="src">{e(i["name"])}</span><br><b>{e(i["now"])}</b> '
        f'<span class="{cls(i["change"])}">{e(i["change"])}</span></div>' for i in idx
    )
    th_html = ""
    if themes:
        th_html = "<table><tr><th>#</th><th>테마</th><th class='r'>등락률</th><th>주도주</th></tr>" + "".join(
            f'<tr><td>{n}</td><td><a href="{e(t["url"])}" target="_blank" rel="noopener">{e(t["name"])}</a></td>'
            f'<td class="r {cls(t["rate"])}">{e(t["rate"])}</td>'
            f'<td class="chips">{"".join(f"<span>{e(s)}</span>" for s in t["stocks"])}</td></tr>'
            for n, t in enumerate(themes, 1)
        ) + "</table>"

    def gtable(rows):
        if not rows:
            return ""
        return "<table><tr><th>종목</th><th class='r'>현재가</th><th class='r'>등락률</th><th class='r'>거래량</th><th class='r'>거래대금</th></tr>" + "".join(
            f'<tr><td><a href="{e(g["url"])}" target="_blank" rel="noopener">{e(g["name"])}</a></td>'
            f'<td class="r">{e(g["price"])}</td><td class="r {cls(g["rate"])}">{e(g["rate"])}</td>'
            f'<td class="r">{e(g["volume"])}</td><td class="r">{e(g["value"])}</td></tr>' for g in rows
        ) + "</table>"

    news_html = ""
    if news:
        news_html = "<ul>" + "".join(
            f'<li><a href="{e(n["link"])}" target="_blank" rel="noopener">{e(n["title"])}</a></li>' for n in news
        ) + "</ul>"

    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(TITLE)} · {e(label)}</title>
<style>{CSS}</style></head><body><main>
<h1>📈 {e(TITLE)}</h1>
<div class="meta">{e(now.strftime('%Y-%m-%d (%a) %H:%M'))} KST · {e(label)} · <a href="archive/index.html">지난 리포트</a></div>
<section><h2>지수</h2><div class="idx">{idx_html or '<span class="err">지수를 가져오지 못했습니다.</span>'}</div></section>
{sec('🔥 주도 테마 TOP 10', th_html, errs['themes'])}
{sec('🚀 코스피 상승률 상위 <span class="src">(' + FILTER_NOTE + ')</span>', gtable(gainers['kospi']), errs['kospi'])}
{sec('🚀 코스닥 상승률 상위 <span class="src">(' + FILTER_NOTE + ')</span>', gtable(gainers['kosdaq']), errs['kosdaq'])}
{sec('📰 증시 뉴스 · 특징주', news_html, errs['news'])}
<footer>데이터: 네이버 금융, Google 뉴스 RSS. {e(FOOTER)}
<details><summary>진단 로그</summary><pre style="white-space:pre-wrap">{e(chr(10).join(DEBUG))}</pre></details></footer>
</main></body></html>"""


def build_archive_index():
    files = sorted((p for p in ARCHIVE.glob("2*.html")), reverse=True)
    li = "".join(f'<li><a href="{p.name}">{p.stem}</a></li>' for p in files)
    page = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>리포트 보관함</title><style>{CSS}</style></head><body><main><h1>📚 리포트 보관함</h1>
<div class="meta"><a href="../index.html">← 최신 리포트</a></div><section><ul>{li}</ul></section></main></body></html>"""
    (ARCHIVE / "index.html").write_text(page, encoding="utf-8")


def main():
    now = datetime.now(KST)
    label = "장중 (오전)" if now.hour < 12 else "장중 (오후)" if now.hour < 15 or (now.hour == 15 and now.minute < 30) else "장 마감"
    idx, _ = safe(fetch_indices)
    themes, e1 = safe(fetch_themes)
    kospi, e2 = safe(fetch_gainers, "KOSPI")
    kosdaq, e3 = safe(fetch_gainers, "KOSDAQ")
    news, e4 = safe(fetch_news)
    errs = {"themes": e1, "kospi": e2, "kosdaq": e3, "news": e4}

    if not (themes or kospi or kosdaq or news):
        print("[ERROR] 모든 소스 실패 - 기존 파일 유지", file=sys.stderr)
        sys.exit(1)

    page = build_html(now, label, idx, themes, {"kospi": kospi, "kosdaq": kosdaq}, news, errs)
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (DOCS / "index.html").write_text(page, encoding="utf-8")
    (ARCHIVE / f"{now:%Y-%m-%d-%H%M}.html").write_text(page.replace('href="archive/index.html"', 'href="index.html"').replace('href="../index.html"', 'href="../index.html"'), encoding="utf-8")
    build_archive_index()
    print(f"OK {now:%Y-%m-%d %H:%M} themes={len(themes)} kospi={len(kospi)} kosdaq={len(kosdaq)} news={len(news)}")


if __name__ == "__main__":
    main()
