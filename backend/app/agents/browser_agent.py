"""Safe social/browser trend agent (robots.txt + rate limits + structural metadata only).

Compliance & Safety Invariants (AGENTS.md Section 2.6):
- Strictly obeys `robots.txt` (fails closed on disallow or unreadable robots.txt).
- Enforces per-domain rate limits and short timeouts.
- Aborts image/media/font network requests in Playwright so competitor artwork is
  never downloaded or forwarded into image-to-image generation.
- Extracts ONLY structural metadata (layout archetypes, color hex palettes, hook
  formats, caption tone, hashtag themes).
- Degrades gracefully to a fallback `StructuralTrendMetadata` payload on any
  timeout, block, missing Playwright runtime, or error — never crashes the pipeline.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from backend.app.agents.schemas import StructuralTrendMetadata
from backend.app.config import Settings, get_settings

logger = logging.getLogger(__name__)

_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_HASHTAG_RE = re.compile(r"#[A-Za-z][A-Za-z0-9_]{1,40}")
_BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font", "stylesheet"})

_LAYOUT_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("split", "split_hero"),
    ("grid", "multi_card_grid"),
    ("carousel", "carousel_story"),
    ("hero", "centered_hero_banner"),
    ("banner", "top_ribbon_banner"),
    ("frame", "festive_border_frame"),
    ("badge", "offer_badge_corner"),
)

DEFAULT_FALLBACK_TRENDS = StructuralTrendMetadata(
    source="fallback",
    status="fallback",
    layout_archetypes=["centered_hero_banner", "festive_border_frame"],
    color_palette_hex=[],
    hook_formats=["warm seasonal greeting", "short value hook"],
    caption_tone="festive, concise, warm, action-oriented",
    hashtag_themes=["festive season", "family moments", "celebration"],
    notes="Graceful fallback trend metadata (no external page scraped).",
)


def _fallback_payload(
    *,
    status: str,
    source: str,
    notes: str,
) -> StructuralTrendMetadata:
    return StructuralTrendMetadata(
        source=source,
        status=status,  # type: ignore[arg-type]
        layout_archetypes=list(DEFAULT_FALLBACK_TRENDS.layout_archetypes),
        color_palette_hex=[],
        hook_formats=list(DEFAULT_FALLBACK_TRENDS.hook_formats),
        caption_tone=DEFAULT_FALLBACK_TRENDS.caption_tone,
        hashtag_themes=list(DEFAULT_FALLBACK_TRENDS.hashtag_themes),
        notes=notes,
    )


class DomainRateLimiter:
    """Simple monotonic per-domain rate limiter."""

    def __init__(self, rps: float = 0.5) -> None:
        self.min_interval = 1.0 / max(rps, 0.05)
        self._last_seen: dict[str, float] = {}

    def acquire(self, domain: str) -> None:
        now = time.monotonic()
        last = self._last_seen.get(domain)
        if last is not None:
            wait = self.min_interval - (now - last)
            if wait > 0:
                time.sleep(wait)
        self._last_seen[domain] = time.monotonic()


class RobotsGuard:
    """Caches parsed `robots.txt` policies per origin and fails closed on errors."""

    def __init__(
        self,
        *,
        user_agent: str,
        timeout_sec: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.timeout_sec = timeout_sec
        self._http = http_client or httpx.Client(timeout=timeout_sec)
        self._cache: dict[str, RobotFileParser | None] = {}

    def is_allowed(self, target_url: str) -> bool:
        parsed = urlparse(target_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return False
        origin = f"{parsed.scheme}://{parsed.netloc}"
        if origin not in self._cache:
            robots_url = urljoin(origin, "/robots.txt")
            try:
                response = self._http.get(
                    robots_url,
                    headers={"User-Agent": self.user_agent},
                    timeout=self.timeout_sec,
                )
                if response.status_code != 200:
                    # Fail closed if robots.txt is missing/forbidden/unreadable.
                    self._cache[origin] = None
                else:
                    parser = RobotFileParser()
                    parser.parse(response.text.splitlines())
                    self._cache[origin] = parser
            except Exception as exc:
                logger.info("robots.txt fetch failed for %s (%s); failing closed.", origin, exc)
                self._cache[origin] = None

        cached = self._cache[origin]
        if cached is None:
            return False
        return bool(cached.can_fetch(self.user_agent, target_url))


def extract_structural_metadata_from_dom(
    *,
    source: str,
    headings: list[str],
    class_tokens: list[str],
    raw_colors: list[str],
    visible_text: str,
) -> StructuralTrendMetadata:
    """Convert raw text/DOM tokens into strictly structural, artwork-free metadata."""
    joined_classes = " ".join(class_tokens).lower()
    layouts: list[str] = []
    for token, archetype in _LAYOUT_KEYWORDS:
        if token in joined_classes and archetype not in layouts:
            layouts.append(archetype)
    if not layouts:
        layouts = ["centered_hero_banner"]

    colors: list[str] = []
    for item in raw_colors:
        for match in _HEX_COLOR_RE.findall(item):
            upper = match.upper()
            if upper not in colors:
                colors.append(upper)
            if len(colors) >= 6:
                break

    hooks = [
        " ".join(h.split())[:80]
        for h in headings
        if h and len(h.strip()) >= 4
    ][:5]

    hashtags: list[str] = []
    for tag in _HASHTAG_RE.findall(visible_text):
        normalized = tag.lstrip("#").lower()
        if len(normalized) >= 3 and not re.fullmatch(r"[0-9a-f]{6}", normalized) and normalized not in hashtags:
            hashtags.append(normalized)
        if len(hashtags) >= 8:
            break

    tone = "warm and celebratory"
    lower_text = visible_text.lower()
    if any(w in lower_text for w in ("minimal", "clean", "modern", "sleek")):
        tone = "minimal, crisp, modern"
    elif any(w in lower_text for w in ("limited", "hurry", "festive", "celebrate")):
        tone = "festive, energetic, action-oriented"

    return StructuralTrendMetadata(
        source=source,
        status="ok",
        layout_archetypes=layouts,
        color_palette_hex=colors,
        hook_formats=hooks or list(DEFAULT_FALLBACK_TRENDS.hook_formats),
        caption_tone=tone,
        hashtag_themes=hashtags or list(DEFAULT_FALLBACK_TRENDS.hashtag_themes),
        notes="Extracted structural metadata only; zero competitor images downloaded.",
    )


def _default_playwright_extractor(
    url: str,
    *,
    user_agent: str,
    timeout_sec: float,
) -> dict[str, Any]:
    """Fetch DOM structural signals via Playwright while aborting all image/media downloads."""
    from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

    timeout_ms = int(max(min(timeout_sec, 15.0), 1.0) * 1000)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(user_agent=user_agent)
            page = context.new_page()
            page.set_default_timeout(timeout_ms)

            # Hard compliance guardrail: never download competitor images/media.
            def _abort_media(route: Any) -> None:
                if route.request.resource_type in _BLOCKED_RESOURCE_TYPES:
                    route.abort()
                else:
                    route.continue_()

            page.route("**/*", _abort_media)
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

            data = page.evaluate(
                """() => {
                    const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
                        .slice(0, 10)
                        .map(el => (el.innerText || '').trim())
                        .filter(Boolean);
                    const classTokens = Array.from(document.querySelectorAll('main, section, article, div'))
                        .slice(0, 60)
                        .map(el => typeof el.className === 'string' ? el.className : '')
                        .filter(Boolean);
                    const rawColors = [];
                    for (const el of Array.from(document.querySelectorAll('body, header, main, section, h1, a')).slice(0, 20)) {
                        const style = window.getComputedStyle(el);
                        rawColors.push(style.color || '', style.backgroundColor || '');
                    }
                    const visibleText = (document.body?.innerText || '').slice(0, 4000);
                    return { headings, classTokens, rawColors, visibleText };
                }"""
            )
            return dict(data)
        finally:
            browser.close()


PageExtractor = Callable[..., dict[str, Any]]


def fetch_structural_trends(
    *,
    brand_query: str,
    festival_name: str | None = None,
    target_urls: list[str] | None = None,
    settings: Settings | None = None,
    robots_guard: RobotsGuard | None = None,
    rate_limiter: DomainRateLimiter | None = None,
    page_extractor: PageExtractor | None = None,
) -> StructuralTrendMetadata:
    """Safely retrieve structural trend metadata with guaranteed graceful fallback."""
    cfg = settings or get_settings()
    urls = [u.strip() for u in (target_urls or []) if u and u.strip()]
    if not urls:
        return _fallback_payload(
            status="fallback",
            source="internal_templates",
            notes=f"No external trend URLs supplied for '{brand_query}' / '{festival_name or 'general'}'.",
        )

    timeout_sec = float(min(cfg.browser_request_timeout_sec, 10))
    guard = robots_guard or RobotsGuard(user_agent=cfg.browser_user_agent, timeout_sec=min(timeout_sec, 5.0))
    limiter = rate_limiter or DomainRateLimiter(rps=cfg.browser_rate_limit_rps)
    extractor = page_extractor or _default_playwright_extractor

    saw_robots_block = False
    saw_timeout = False

    for url in urls[:3]:
        parsed = urlparse(url)
        if not guard.is_allowed(url):
            saw_robots_block = True
            logger.info("Skipping %s: disallowed or unreadable robots.txt.", url)
            continue

        limiter.acquire(parsed.netloc)
        try:
            dom_data = extractor(
                url,
                user_agent=cfg.browser_user_agent,
                timeout_sec=timeout_sec,
            )
            return extract_structural_metadata_from_dom(
                source=parsed.netloc,
                headings=list(dom_data.get("headings", [])),
                class_tokens=list(dom_data.get("classTokens", [])),
                raw_colors=list(dom_data.get("rawColors", [])),
                visible_text=str(dom_data.get("visibleText", "")),
            )
        except TimeoutError as exc:
            saw_timeout = True
            logger.warning("Trend fetch timed out for %s: %s", url, exc)
        except Exception as exc:
            # Handle Playwright TimeoutError or network/import errors gracefully.
            if "timeout" in type(exc).__name__.lower() or "timeout" in str(exc).lower():
                saw_timeout = True
            logger.warning("Trend fetch failed safely for %s: %s", url, exc)

    if saw_timeout:
        return _fallback_payload(
            status="timeout",
            source="fallback",
            notes="Trend source timed out; degraded gracefully to fallback metadata.",
        )
    if saw_robots_block:
        return _fallback_payload(
            status="robots_disallowed",
            source="fallback",
            notes="Target URL disallowed by robots.txt; degraded gracefully to fallback metadata.",
        )
    return _fallback_payload(
        status="error",
        source="fallback",
        notes="External trend source unavailable; degraded gracefully to fallback metadata.",
    )
