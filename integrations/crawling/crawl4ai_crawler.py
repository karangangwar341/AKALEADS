from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from integrations.crawling.ssrf import UnsafeURLError, validate_safe_url

logger = logging.getLogger("aka.crawling.crawl4ai")

# Cap headless Chromium concurrency to protect RAM on local machines and 4 GB VPS nodes
_BROWSER_SEMAPHORE: asyncio.Semaphore | None = None


def _get_semaphore() -> asyncio.Semaphore:
    global _BROWSER_SEMAPHORE
    if _BROWSER_SEMAPHORE is None:
        _BROWSER_SEMAPHORE = asyncio.Semaphore(1)
    return _BROWSER_SEMAPHORE


def is_crawl4ai_available() -> bool:
    try:
        import importlib.util

        return importlib.util.find_spec("crawl4ai") is not None
    except Exception:
        return False


@dataclass
class BrowserCrawlResult:
    final_url: str
    http_status: int | None
    html: str
    markdown_excerpt: str


def _build_safe_markdown(raw_md: Any, max_chars: int = 4000) -> str:
    if raw_md is None:
        return ""
    if isinstance(raw_md, str):
        text = raw_md
    else:
        text = getattr(raw_md, "fit_markdown", "") or getattr(raw_md, "raw_markdown", "") or str(raw_md)
    cleaned = " ".join(text.split())
    return cleaned[:max_chars]


async def crawl_with_crawl4ai(
    raw_url: str,
    *,
    timeout_ms: int = 20000,
    max_markdown_chars: int = 4000,
) -> BrowserCrawlResult | None:
    """
    SSRF-safe headless Chromium crawler powered by open-source Crawl4AI.
    - Always runs validate_safe_url() BEFORE launching the browser.
    - Re-validates the final navigated URL after redirects/JS navigation.
    - Caps concurrency to 1 browser page at a time to protect memory.
    - Returns None gracefully if Crawl4AI is unavailable or the page times out.
    """
    try:
        safe_url = validate_safe_url(raw_url)
    except UnsafeURLError:
        raise

    if not is_crawl4ai_available():
        logger.info("crawl4ai.unavailable skipping browser render for %s", safe_url)
        return None

    sem = _get_semaphore()
    async with sem:
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig

            browser_cfg = BrowserConfig(
                headless=True,
                verbose=False,
                text_mode=False,
                extra_args=[
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                    "--disable-gpu",
                ],
            )
            run_cfg = CrawlerRunConfig(
                cache_mode=CacheMode.BYPASS,
                page_timeout=timeout_ms,
                wait_until="domcontentloaded",
                delay_before_return_html=1.5,
                word_count_threshold=5,
                exclude_external_links=False,
                process_iframes=False,
                verbose=False,
            )

            async with AsyncWebCrawler(config=browser_cfg) as crawler:
                result = await crawler.arun(url=safe_url, config=run_cfg)

            if not result or not getattr(result, "success", False):
                err = getattr(result, "error_message", "unknown error") if result else "empty result"
                logger.warning("crawl4ai.render_failed url=%s error=%s", safe_url, err)
                return None

            final_url = str(getattr(result, "url", "") or safe_url)
            parsed = urlparse(final_url)
            if parsed.scheme not in {"http", "https"}:
                raise UnsafeURLError(f"Browser redirected to disallowed scheme: {parsed.scheme}")
            # Re-verify final destination against SSRF policy
            validate_safe_url(final_url)

            html = str(getattr(result, "html", "") or "")
            status_code = getattr(result, "status_code", None)
            md_excerpt = _build_safe_markdown(getattr(result, "markdown", None), max_chars=max_markdown_chars)
            return BrowserCrawlResult(
                final_url=final_url,
                http_status=int(status_code) if isinstance(status_code, int) else 200,
                html=html,
                markdown_excerpt=md_excerpt,
            )
        except UnsafeURLError:
            raise
        except Exception as exc:
            logger.warning("crawl4ai.exception url=%s error=%s", safe_url, exc)
            return None
