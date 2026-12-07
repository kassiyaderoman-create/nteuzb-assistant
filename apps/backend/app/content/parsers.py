"""Parsers for the website's existing public HTML (character pages, guide cards,
featured videos, curated Arc markup). Pure functions: HTML in, dicts out.
Fields that the page does not contain are simply absent; nothing is invented.
"""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup, Tag

YOUTUBE_ID = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?v=|shorts/|embed/))([A-Za-z0-9_-]{11})")


def clean(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def youtube_id(url: str | None) -> str | None:
    match = YOUTUBE_ID.search(url or "")
    return match.group(1) if match else None


def _dl_pairs(dl: Tag | None) -> list[dict[str, str]]:
    if dl is None:
        return []
    pairs = []
    for dt in dl.find_all("dt"):
        dd = dt.find_next_sibling("dd")
        if dd is not None:
            pairs.append({"label": clean(dt.get_text(" ")), "value": clean(dd.get_text(" "))})
    return pairs


def parse_character_page(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    result: dict[str, Any] = {}
    intro = soup.select_one("header.wiki-intro")
    if intro:
        result["name"] = clean(intro.find("h1").get_text()) if intro.find("h1") else None
        subtitle = intro.find("p")
        if subtitle:
            result["subtitle"] = clean(subtitle.get_text())
    build = soup.select_one("section.build-panel dl.build-grid")
    if build:
        result["build"] = _dl_pairs(build)
        source = soup.select_one("section.build-panel .build-source a[href]")
        if source:
            result["build_source"] = source["href"]
    image = soup.select_one(".profile-art img[src]")
    if image:
        result["image"] = image["src"]
    combat = soup.select_one("section.combat-guide")
    if combat:
        first = combat.find("p")
        line = clean(first.get_text(" ")) if first else ""
        role = re.search(r"Jangdagi roli:\s*(.+?)\.(?:\s|$)", line)
        element = re.search(r"Zarar turi:\s*(.+?)\.?$", line)
        if role:
            result["role"] = role.group(1).strip()
        if element:
            result["damage_type"] = element.group(1).strip().rstrip(".")
        result["stats"] = _dl_pairs(combat.select_one("dl.combat-stats"))
        result["skills"] = _dl_pairs(combat.select_one("dl.combat-skills"))
    story = soup.select_one("section.character-story")
    if story:
        sections = []
        for heading in story.find_all("h3"):
            paragraph = heading.find_next_sibling("p")
            if paragraph:
                sections.append({"title": clean(heading.get_text()), "text": clean(paragraph.get_text(" "))})
        result["story"] = sections
        affiliation = story.select_one("p.eyebrow")
        if affiliation:
            result["affiliation"] = clean(affiliation.get_text())
    sources = [a["href"] for a in soup.select("details.profile-sources a[href]") if a["href"].startswith("https://")]
    if sources:
        result["sources"] = sorted(set(sources))
    return {key: value for key, value in result.items() if value not in (None, [], "")}


def parse_arc_markup(markup: str) -> dict[str, Any]:
    soup = BeautifulSoup(markup, "html.parser")
    result: dict[str, Any] = {}
    item = soup.find("li")
    if isinstance(item, Tag) and item.get("data-location-category"):
        result["rank"] = item["data-location-category"]
    image = soup.find("img", src=True)
    if image:
        result["image"] = image["src"]
    tag = soup.select_one(".arc-tag")
    if tag:
        text = clean(tag.get_text())
        result["tag"] = text
        if "·" in text:
            result["type"] = clean(text.split("·", 1)[1])
    stats = _dl_pairs(soup.select_one(".arc-detail dl"))
    if stats:
        result["stats"] = stats
    texts = []
    for paragraph in soup.select(".arc-detail > p"):
        if paragraph.find("a"):
            continue
        texts.append(clean(paragraph.get_text(" ")))
    if texts:
        result["effects"] = texts
    source = soup.select_one(".arc-detail a[href^='https://']")
    if source:
        result["source"] = source["href"]
    return result


def parse_character_card(markup: str) -> dict[str, Any]:
    soup = BeautifulSoup(markup, "html.parser")
    image = soup.find("img", src=True)
    blurb = soup.select_one(".card-body p")
    return {k: v for k, v in {"image": image["src"] if image else None,
                              "blurb": clean(blurb.get_text()) if blurb else None}.items() if v}


GUIDE_CATEGORIES = {"start": ("beginner", "Boshlang‘ich"), "city": ("city", "Shahar hayoti")}


def parse_guide_cards(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    guides = []
    for card in soup.select("#qollanmalar article.card"):
        title = card.find("h3")
        if not title:
            continue
        link = card.select_one("a.text-link[href]")
        image = card.find("img", src=True)
        description = card.select_one(".card-body > p")
        steps = [clean(li.get_text(" ")) for li in card.select("details ol li")]
        code, label = GUIDE_CATEGORIES.get(card.get("data-category", ""), ("general", "Umumiy"))
        guides.append({k: v for k, v in {
            "title": clean(title.get_text()),
            "description": clean(description.get_text(" ")) if description else None,
            "image": image["src"] if image else None,
            "image_alt": image.get("alt") or None if image else None,
            "page": link["href"] if link else None,
            "steps": steps or None,
            "category": code,
            "category_label": label,
        }.items() if v})
    return guides


def parse_featured_videos(html: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "html.parser")
    videos = []
    for section in soup.select("main section"):
        anchor = section.select_one("a.video-image[href]")
        heading = section.find(["h1", "h2"])
        if not anchor or not heading or not youtube_id(anchor["href"]):
            continue
        description = heading.find_next_sibling("p")
        image = anchor.find("img", src=True)
        videos.append({k: v for k, v in {
            "title": clean(heading.get_text()),
            "description": clean(description.get_text(" ")) if description else None,
            "url": anchor["href"],
            "image": image["src"] if image else None,
        }.items() if v})
    return videos
