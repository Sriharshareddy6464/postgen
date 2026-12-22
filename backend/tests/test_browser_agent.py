"""Offline mocked tests for robots.txt-compliant Playwright Trend Agent."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from backend.app.agents.browser_agent import (
    DomainRateLimiter,
    RobotsGuard,
    fetch_structural_trends,
)
from backend.app.config import Settings


@pytest.mark.unit
@pytest.mark.compliance
def test_robots_disallow_degrades_gracefully_without_scraping() -> None:
    mock_http = MagicMock()
    robots_resp = MagicMock(status_code=200, text="User-agent: *\nDisallow: /")
    mock_http.get.return_value = robots_resp

    extractor_called = False

    def _should_not_run(*args, **kwargs):  # type: ignore[no-untyped-def]
        nonlocal extractor_called
        extractor_called = True
        return {}

    guard = RobotsGuard(user_agent="PostGenTrendBot/1.0", http_client=mock_http)
    result = fetch_structural_trends(
        brand_query="Maggi",
        festival_name="Christmas",
        target_urls=["https://example.com/trends/christmas"],
        settings=Settings(browser_rate_limit_rps=100.0),
        robots_guard=guard,
        rate_limiter=DomainRateLimiter(rps=100.0),
        page_extractor=_should_not_run,
    )
    assert extractor_called is False
    assert result.status == "robots_disallowed"
    assert result.layout_archetypes


@pytest.mark.unit
@pytest.mark.compliance
def test_robots_fetch_failure_fails_closed() -> None:
    mock_http = MagicMock()
    mock_http.get.side_effect = RuntimeError("network blocked")
    guard = RobotsGuard(user_agent="PostGenTrendBot/1.0", http_client=mock_http)
    assert guard.is_allowed("https://example.com/anything") is False


@pytest.mark.unit
def test_timeout_degrades_gracefully_to_fallback_payload() -> None:
    guard = MagicMock()
    guard.is_allowed.return_value = True

    def _timeout_extractor(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise TimeoutError("Playwright navigation timed out")

    result = fetch_structural_trends(
        brand_query="Aura Spice Co.",
        festival_name="Diwali",
        target_urls=["https://example.com/diwali"],
        robots_guard=guard,
        rate_limiter=DomainRateLimiter(rps=100.0),
        page_extractor=_timeout_extractor,
    )
    assert result.status == "timeout"
    assert result.source == "fallback"
    assert result.layout_archetypes


@pytest.mark.unit
@pytest.mark.compliance
def test_structural_extraction_returns_no_competitor_images() -> None:
    guard = MagicMock()
    guard.is_allowed.return_value = True

    def _mock_dom(*args, **kwargs):  # type: ignore[no-untyped-def]
        return {
            "headings": ["Celebrate Festive Warmth", "Cozy Winter Evenings"],
            "classTokens": ["hero-banner", "festive-frame-card", "split-grid"],
            "rawColors": ["#B22222", "#FFD700", "rgb(0,0,0)"],
            "visibleText": "Celebrate #ChristmasWarmth #FestiveVibes #B22222 minimal festive style",
            "images": ["https://competitor.example/copyrighted.jpg"],
        }

    result = fetch_structural_trends(
        brand_query="Maggi",
        festival_name="Christmas",
        target_urls=["https://example.com/christmas-ideas"],
        robots_guard=guard,
        rate_limiter=DomainRateLimiter(rps=100.0),
        page_extractor=_mock_dom,
    )
    assert result.status == "ok"
    assert "centered_hero_banner" in result.layout_archetypes
    assert "festive_border_frame" in result.layout_archetypes
    assert "#B22222" in result.color_palette_hex
    assert "christmaswarmth" in result.hashtag_themes
    dumped = result.model_dump()
    assert "images" not in dumped
    assert "copyrighted.jpg" not in str(dumped)


@pytest.mark.unit
def test_empty_urls_returns_fallback_payload() -> None:
    result = fetch_structural_trends(brand_query="Maggi", festival_name="Christmas", target_urls=[])
    assert result.status == "fallback"
    assert result.source == "internal_templates"
