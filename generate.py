#!/usr/bin/env python3
"""한국 증시 주도 테마/주도주/뉴스 리포트 생성기.

실행하면 docs/index.html (최신본)과 docs/archive/날짜-시각.html (보관본)을 만든다.
각 섹션은 독립적으로 실패해도 나머지는 계속 만들어진다.
"""
import html
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

KST = ZoneInfo("Asia/Seoul")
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
def fetch_indices():
    soup = BeautifulSoup(get(f"{NAVER}/sise/", "euc-kr").text, "html.parser")
    out = []
    for key, name in (("KOSPI", "코스피"), ("KOSDAQ", "코스닥")):
        now = txt(soup.select_one(f"#{key}_now"))
        chg = txt(soup.select_one(f"#{key}_change"))
        if now:
            out.append({"name": name, "now": now, "change": chg})
    if not out:
        DEBUG.append("indices: 0건 파싱. " + snippet(soup))
    return out


def fetch_themes(limit=10):
    soup = BeautifulSoup(get(f"{NAVER}/sise/theme.naver", "euc-kr").text, "html.parser")
    rows = []
    for tr in soup.select("table.type_1 tr"):
        name_td = tr.select_one("td.col_type1")
        if not name_td or not name_td.a:
            continue
        rate = txt(tr.select_one("td.col_type2"))
        stocks = []
        for a in tr.select("a[href*='/item/main']"):
            n = txt(a)
            if n and n not in stocks:
                stocks.append(n)
        rows.append({
            "name": txt(name_td),
            "rate": rate,
            "stocks": stocks[:3],
            "url": NAVER + name_td.a["href"] if name_td.a["href"].startswith("/") else name_td.a["href"],
        })
        if len(rows) >= limit:
            break
    if not rows:
        DEBUG.append("themes: 0건 파싱. " + snippet(soup))
    return rows


def fetch_gainers(sosok, limit=10):
    soup = BeautifulSoup(get(f"{NAVER}/sise/sise_rise.naver?sosok={sosok}", "euc-kr").text, "html.parser")
    rows = []
    for tr in soup.select("table.type_2 tr"):
        tds = tr.find_all("td")
        if len(tds) < 10 or not tds[1].a:
            continue
        rows.append({
            "name": txt(tds[1]),
            "price": txt(tds[2]),
            "rate": txt(tds[4]),
            "volume": txt(tds[5]),
            "url": NAVER + tds[1].a["href"],
        })
        if len(rows) >= limit:
            break
    if not rows:
        DEBUG.append(f"gainers sosok={sosok}: 0건 파싱. " + snippet(soup))
    return rows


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
        return "<table><tr><th>종목</th><th class='r'>현재가</th><th class='r'>등락률</th><th class='r'>거래량</th></tr>" + "".join(
            f'<tr><td><a href="{e(g["url"])}" target="_blank" rel="noopener">{e(g["name"])}</a></td>'
            f'<td class="r">{e(g["price"])}</td><td class="r {cls(g["rate"])}">{e(g["rate"])}</td>'
            f'<td class="r">{e(g["volume"])}</td></tr>' for g in rows
        ) + "</table>"

    news_html = ""
    if news:
        news_html = "<ul>" + "".join(
            f'<li><a href="{e(n["link"])}" target="_blank" rel="noopener">{e(n["title"])}</a></li>' for n in news
        ) + "</ul>"

    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>한국 증시 주도 테마 · {e(label)}</title>
<style>{CSS}</style></head><body><main>
<h1>📈 한국 증시 주도 테마 리포트</h1>
<div class="meta">{e(now.strftime('%Y-%m-%d (%a) %H:%M'))} KST · {e(label)} · <a href="archive/index.html">지난 리포트</a></div>
<section><h2>지수</h2><div class="idx">{idx_html or '<span class="err">지수를 가져오지 못했습니다.</span>'}</div></section>
{sec('🔥 주도 테마 TOP 10', th_html, errs['themes'])}
{sec('🚀 코스피 상승률 상위', gtable(gainers['kospi']), errs['kospi'])}
{sec('🚀 코스닥 상승률 상위', gtable(gainers['kosdaq']), errs['kosdaq'])}
{sec('📰 증시 뉴스 · 특징주', news_html, errs['news'])}
<footer>데이터: 네이버 금융, Google 뉴스 RSS. 자동 생성 자료이며 투자 판단의 책임은 본인에게 있습니다.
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
    kospi, e2 = safe(fetch_gainers, 0)
    kosdaq, e3 = safe(fetch_gainers, 1)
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
