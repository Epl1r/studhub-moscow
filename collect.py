from __future__ import annotations

import asyncio
import hashlib
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

try:
    import httpx
except ImportError:
    httpx = None

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

BASE_DIR = Path(__file__).resolve().parent
SOURCES_FILE = BASE_DIR / "sources.json"
OUTPUT_FILE = BASE_DIR / "docs" / "data" / "items.json"

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)

RELEVANT_HINT_WORDS = (
    "стажиров", "практик", "хакатон", "кейс", "чемпионат", "студент",
    "мероприят", "лекц", "митап", "форум", "конкурс", "intern", "camp",
    "junior", "ваканс", "программ", "event", "hackathon",
)

SYSTEM_PROMPT = """Ты — ИИ-агент для отбора студенческих возможностей в Москве (офлайн/гибрид в Москве и онлайн для всей России).
Целевые направления: "IT и технологии", "Бизнес", "Финансы", "Менеджмент".
Проанализируй текст и верни СТРОГО валидный JSON:
{
  "is_relevant": true | false,
  "relevance_score": 0.0..1.0,
  "title": "Короткий заголовок до 100 символов",
  "summary": "Суть предложения в 1-2 предложениях",
  "kind": "internship" | "practice" | "event",
  "tracks": ["IT и технологии", "Бизнес", "Финансы", "Менеджмент"],
  "city": "Москва" | "Онлайн" | "Гибрид (Москва)",
  "format": "Офлайн" | "Онлайн" | "Гибрид",
  "organization": "Название компании/вуза или пустая строка",
  "deadline": "Дата дедлайна или null",
  "compensation": "Зарплата/призовой фонд или null",
  "tags": ["до 4 коротких тегов"]
}
Отклоняй рекламу платных курсов без стажировки, спам, вакансии для senior (опыт 3+ лет) и офлайн-события строго в других городах.
"""


def build_fingerprint(title: str, url: str) -> str:
    norm_title = re.sub(r"\W+", " ", title.lower()).strip()[:90]
    norm_url = url.split("?")[0].rstrip("/").lower()
    return hashlib.sha256(f"{norm_url}|{norm_title}".encode("utf-8")).hexdigest()[:24]


def parse_telegram_html(html_text: str, source: dict[str, Any], limit: int = 15) -> list[dict[str, Any]]:
    channel = source["identifier"].lstrip("@").strip("/")
    items: list[dict[str, Any]] = []

    if BeautifulSoup is not None:
        soup = BeautifulSoup(html_text, "html.parser")
        for wrap in soup.select("div.tgme_widget_message_wrap")[-limit:]:
            msg_el = wrap.select_one("div.tgme_widget_message")
            text_el = wrap.select_one("div.tgme_widget_message_text")
            if not text_el:
                continue
            raw_text = text_el.get_text("\n", strip=True)
            if len(raw_text) < 35:
                continue
            post_attr = msg_el.get("data-post", "") if msg_el else ""
            post_id = post_attr.split("/")[-1] if "/" in post_attr else None
            url = f"https://t.me/{channel}/{post_id}" if post_id else f"https://t.me/s/{channel}"
            time_el = wrap.select_one("time")
            published_at = time_el.get("datetime") if time_el else None
            items.append({
                "source_name": source["name"],
                "source_type": "telegram",
                "title": raw_text.splitlines()[0][:120].strip(),
                "raw_text": raw_text[:2500],
                "url": url,
                "published_at": published_at,
            })
        return items

    pattern = re.compile(
        r'data-post="(?P<post>[^"]+)"[^>]*>.*?class="tgme_widget_message_text[^"]*"[^>]*>(?P<text>.*?)</div>',
        re.DOTALL,
    )
    for m in list(pattern.finditer(html_text))[-limit:]:
        post_attr = m.group("post")
        cleaned = re.sub(r"<br\s*/?>", "\n", m.group("text"))
        cleaned = html.unescape(re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", cleaned))).strip()
        if len(cleaned) < 35:
            continue
        post_id = post_attr.split("/")[-1] if "/" in post_attr else None
        url = f"https://t.me/{channel}/{post_id}" if post_id else f"https://t.me/s/{channel}"
        items.append({
            "source_name": source["name"],
            "source_type": "telegram",
            "title": cleaned.splitlines()[0][:120].strip(),
            "raw_text": cleaned[:2500],
            "url": url,
            "published_at": None,
        })
    return items


def parse_rss_xml(xml_text: str, source: dict[str, Any], limit: int = 15) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    root = ET.fromstring(xml_text)
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or source["identifier"]).strip()
        desc = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))).strip()
        if title:
            items.append({
                "source_name": source["name"],
                "source_type": "rss",
                "title": title[:160],
                "raw_text": f"{title}\n{desc}"[:2500],
                "url": link,
                "published_at": (item.findtext("pubDate") or "").strip() or None,
            })
    return items


def parse_website_html(html_text: str, source: dict[str, Any], limit: int = 15) -> list[dict[str, Any]]:
    base_url = source["identifier"]
    items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    if BeautifulSoup is not None:
        soup = BeautifulSoup(html_text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg"]):
            tag.decompose()
        for card in soup.select("article, [class*='card'], [class*='vacancy'], [class*='event'], [class*='internship'], [class*='hackathon']"):
            text = card.get_text(" ", strip=True)
            if len(text) < 40 or len(text) > 1800 or not any(w in text.lower() for w in RELEVANT_HINT_WORDS):
                continue
            link_el = card.find("a", href=True)
            href = urljoin(base_url, link_el["href"]) if link_el else base_url
            if href in seen_urls or href.startswith(("mailto:", "javascript:")):
                continue
            heading = card.find(["h1", "h2", "h3", "h4"])
            title = heading.get_text(" ", strip=True) if heading else text[:110]
            seen_urls.add(href)
            items.append({
                "source_name": source["name"],
                "source_type": "website",
                "title": title[:160],
                "raw_text": text[:2500],
                "url": href,
                "published_at": None,
            })
            if len(items) >= limit:
                return items
        if not items:
            base_host = urlparse(base_url).netloc
            for a_tag in soup.find_all("a", href=True):
                anchor_text = a_tag.get_text(" ", strip=True)
                if len(anchor_text) < 18 or len(anchor_text) > 220 or not any(w in anchor_text.lower() for w in RELEVANT_HINT_WORDS):
                    continue
                href = urljoin(base_url, a_tag["href"])
                if href in seen_urls or urlparse(href).netloc != base_host:
                    continue
                seen_urls.add(href)
                items.append({
                    "source_name": source["name"],
                    "source_type": "website",
                    "title": anchor_text[:160],
                    "raw_text": anchor_text,
                    "url": href,
                    "published_at": None,
                })
                if len(items) >= limit:
                    break
        return items

    a_pattern = re.compile(r'<a[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<label>.*?)</a>', re.DOTALL | re.IGNORECASE)
    for m in a_pattern.finditer(html_text):
        label = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group("label")))).strip()
        if len(label) < 20 or len(label) > 220 or not any(w in label.lower() for w in RELEVANT_HINT_WORDS):
            continue
        href = urljoin(base_url, m.group("href"))
        if href in seen_urls:
            continue
        seen_urls.add(href)
        items.append({
            "source_name": source["name"],
            "source_type": "website",
            "title": label[:160],
            "raw_text": label,
            "url": href,
            "published_at": None,
        })
        if len(items) >= limit:
            break
    return items


class RuleBasedClassifier:
    NON_MOSCOW = ("только в санкт-петербурге", "офлайн в казани", "офлайн в новосибирске", "офлайн в екатеринбурге")
    SPAM = ("промокод на скидку", "купите курс", "разыгрываем айфон", "подпишись на канал")
    TRACKS = {
        "IT и технологии": ("python", "java", "frontend", "backend", "разработ", "программист", "ml", "ai", "ии", "data", "аналитик данн", "devops", "qa", "хакатон", "it-", "ит-", "яндекс", "vk", "codenrock"),
        "Бизнес": ("бизнес", "консалтинг", "кейс-чемпионат", "кейс", "стратег", "маркетинг", "продаж", "e-com", "ozon", "changellenge"),
        "Финансы": ("финанс", "банк", "инвестиц", "аудит", "экономик", "m&a", "сбер", "т-банк", "альфа-банк", "втб", "финтех", "финунивер"),
        "Менеджмент": ("менеджмент", "менеджер", "product", "project", "продакт", "проджект", "лидерск", "управлен", "операцион"),
    }
    PRACTICE_W = ("практик", "производственн", "учебн", "преддипломн")
    INTERN_W = ("стажиров", "стажёр", "стажер", "intern", "лидерская программа", "camp", "т-старт")
    EVENT_W = ("хакатон", "кейс-чемпионат", "митап", "лекци", "форум", "конференц", "воркшоп", "вебинар", "фестивал", "турнир", "соревнован")
    DATE_RE = re.compile(r"(до\s+\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:\s+\d{4})?|\d{1,2}\.\d{2}\.\d{4})", re.IGNORECASE)
    MONEY_RE = re.compile(r"((?:от\s+|до\s+|призовой фонд\s+)?\d[\d\s]{3,}\s*(?:₽|руб\.?|рублей|тыс\.?\s*₽))", re.IGNORECASE)

    def classify(self, item: dict[str, Any]) -> Optional[dict[str, Any]]:
        text = f"{item['title']}\n{item['raw_text']}"
        low = text.lower()
        if any(s in low for s in self.SPAM):
            return None
        if any(c in low for c in self.NON_MOSCOW) and "онлайн" not in low:
            return None
        if re.search(r"опыт\s+от\s+[3-9]\s+лет|senior\b|lead\b", low) and "стажиров" not in low:
            return None

        is_event = any(w in low for w in self.EVENT_W)
        is_practice = any(w in low for w in self.PRACTICE_W)
        is_intern = any(w in low for w in self.INTERN_W)
        if not (is_event or is_practice or is_intern):
            return None

        kind = "event" if (is_event and not is_intern) else ("practice" if (is_practice and not is_intern) else "internship")
        tracks = [t for t, words in self.TRACKS.items() if any(w in low for w in words)]
        if not tracks:
            tracks = ["IT и технологии"] if "it" in item["source_name"].lower() else ["Бизнес"]

        has_moscow = any(w in low for w in ("москв", "мск", "moscow"))
        has_online = any(w in low for w in ("онлайн", "удален", "удалён", "online", "вся россия"))
        if "гибрид" in low or (has_moscow and has_online):
            city, fmt = "Гибрид (Москва)", "Гибрид"
        elif has_moscow:
            city, fmt = "Москва", "Офлайн"
        else:
            city, fmt = "Онлайн", "Онлайн"

        dl = self.DATE_RE.search(text)
        money = self.MONEY_RE.search(text)
        clean_lines = [ln.strip() for ln in item["raw_text"].splitlines() if len(ln.strip()) > 12]
        summary = " ".join(clean_lines[:2])[:260] if clean_lines else item["title"]
        title = item["title"].strip()[:100]
        score = min(0.65 + (0.15 if has_moscow else 0) + (0.08 if len(tracks) >= 2 else 0) + (0.07 if dl else 0) + (0.05 if money else 0), 0.99)

        return {
            "fingerprint": build_fingerprint(title, item["url"]),
            "title": title,
            "summary": summary,
            "kind": kind,
            "tracks": tracks,
            "city": city,
            "format": fmt,
            "organization": item["source_name"].split("—")[0].split("|")[0].strip(),
            "deadline": dl.group(1).strip() if dl else None,
            "compensation": money.group(1).strip() if money else None,
            "source_name": item["source_name"],
            "source_type": item["source_type"],
            "source_url": item["url"],
            "relevance_score": round(score, 2),
            "tags": [t.split()[0] for t in tracks[:2]] + [{"internship": "Стажировка", "practice": "Практика", "event": "Мероприятие"}[kind]],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }


async def analyze_with_llm(item: dict[str, Any], client: Any, model: str, fallback: RuleBasedClassifier) -> Optional[dict[str, Any]]:
    if client is None:
        return fallback.classify(item)
    prompt = f"Источник: {item['source_name']} ({item['source_type']})\nСсылка: {item['url']}\nЗаголовок: {item['title']}\nТекст:\n{item['raw_text'][:1800]}"
    try:
        resp = await client.chat.completions.create(
            model=model,
            temperature=0.1,
            response_format={"type": "json_object"},
            messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
        )
        data = json.loads(resp.choices[0].message.content or "{}")
        if not data.get("is_relevant"):
            return None
        kind = data.get("kind", "event")
        if kind not in ("internship", "practice", "event"):
            kind = "event"
        title = str(data.get("title") or item["title"]).strip()[:120]
        tracks = data.get("tracks") or ["IT и технологии"]
        return {
            "fingerprint": build_fingerprint(title, item["url"]),
            "title": title,
            "summary": str(data.get("summary") or item["raw_text"][:240]).strip()[:350],
            "kind": kind,
            "tracks": [str(t) for t in (tracks if isinstance(tracks, list) else [tracks])[:4]],
            "city": str(data.get("city") or "Москва"),
            "format": str(data.get("format") or "Онлайн"),
            "organization": str(data.get("organization") or ""),
            "deadline": data.get("deadline"),
            "compensation": data.get("compensation"),
            "source_name": item["source_name"],
            "source_type": item["source_type"],
            "source_url": item["url"],
            "relevance_score": float(data.get("relevance_score", 0.75)),
            "tags": [str(t) for t in (data.get("tags") or [])[:4]],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception:
        return fallback.classify(item)


async def fetch_source(source: dict[str, Any], limit: int = 15) -> list[dict[str, Any]]:
    src_type = source["type"]
    url = f"https://t.me/s/{source['identifier'].lstrip('@').strip('/')}" if src_type == "telegram" else source["identifier"]
    try:
        if httpx is not None:
            async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15.0) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                body = resp.text
        else:
            req = Request(url, headers={"User-Agent": USER_AGENT})
            with urlopen(req, timeout=15.0) as resp:
                body = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        print(f"[warn] {source['name']}: {exc}")
        return []

    if src_type == "telegram":
        return parse_telegram_html(body, source, limit=limit)
    if src_type == "rss" or body.lstrip().startswith("<?xml") or "<rss" in body[:300]:
        return parse_rss_xml(body, source, limit=limit)
    return parse_website_html(body, source, limit=limit)


async def send_telegram_digest(new_items: list[dict[str, Any]]) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id or not new_items or httpx is None:
        return

    labels = {"internship": "Стажировка", "practice": "Практика", "event": "Мероприятие"}
    lines = ["Новые студенческие возможности (Москва / Онлайн):\n"]
    for i, it in enumerate(new_items[:8], 1):
        dl = f" | Дедлайн: {it['deadline']}" if it.get("deadline") else ""
        lines.append(f"{i}. [{labels.get(it['kind'], it['kind'])}] {it['title']}\n   {it['city']}{dl}\n   {it['source_url']}\n")

    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    async with httpx.AsyncClient(timeout=15.0) as client:
        await client.post(api_url, json={"chat_id": chat_id, "text": "\n".join(lines), "disable_web_page_preview": True})


async def main() -> None:
    sources = [s for s in json.loads(SOURCES_FILE.read_text(encoding="utf-8")) if s.get("enabled", True)]

    existing_items: list[dict[str, Any]] = []
    if OUTPUT_FILE.exists():
        try:
            existing_items = json.loads(OUTPUT_FILE.read_text(encoding="utf-8")).get("items", [])
        except Exception:
            existing_items = []
    by_fp = {it["fingerprint"]: it for it in existing_items if it.get("fingerprint")}

    llm_key = os.getenv("LLM_API_KEY", "").strip()
    llm_base = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1").strip()
    llm_model = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile").strip()
    client = None
    if llm_key:
        try:
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=llm_key, base_url=llm_base)
        except ImportError:
            client = None

    fallback = RuleBasedClassifier()
    sem = asyncio.Semaphore(5)

    async def _bounded_fetch(src: dict[str, Any]) -> list[dict[str, Any]]:
        async with sem:
            return await fetch_source(src)

    raw_batches = await asyncio.gather(*(_bounded_fetch(s) for s in sources))
    raw_items = [it for batch in raw_batches for it in batch]

    async def _bounded_analyze(item: dict[str, Any]) -> Optional[dict[str, Any]]:
        async with sem:
            return await analyze_with_llm(item, client, llm_model, fallback)

    analyzed = await asyncio.gather(*(_bounded_analyze(it) for it in raw_items))

    newly_added: list[dict[str, Any]] = []
    for opp in analyzed:
        if not opp:
            continue
        fp = opp["fingerprint"]
        if fp not in by_fp:
            newly_added.append(opp)
        by_fp[fp] = opp

    merged = sorted(by_fp.values(), key=lambda x: (x.get("relevance_score", 0), x.get("created_at", "")), reverse=True)[:300]
    stats = {
        "total": len(merged),
        "internship": sum(1 for x in merged if x.get("kind") == "internship"),
        "practice": sum(1 for x in merged if x.get("kind") == "practice"),
        "event": sum(1 for x in merged if x.get("kind") == "event"),
        "sources_count": len(sources),
    }

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps(
            {
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "mode": f"llm:{llm_model}" if client else "heuristic",
                "stats": stats,
                "items": merged,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print(f"Done: sources={len(sources)}, raw={len(raw_items)}, new={len(newly_added)}, total={len(merged)}")
    await send_telegram_digest(newly_added)


if __name__ == "__main__":
    asyncio.run(main())
