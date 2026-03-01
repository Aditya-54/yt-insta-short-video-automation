"""
DuckDuckGo search wrapper for topic research.
Used by ScriptAgent to gather context before script generation.
Also provides trending topic search and YouTube clip discovery for ResearchAgent.
"""
from duckduckgo_search import DDGS
import logging
import re

logger = logging.getLogger("services.search")
YT_URL_PATTERN = re.compile(
    r"https?://(?:www\.)?(?:youtube\.com/watch\?v=|youtu\.be/)[\w-]+"
)


def research_topic(topic: str, max_results: int = 5) -> str:
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(topic, max_results=max_results))

        if not results:
            return f"No research found for: {topic}"

        lines = []
        for r in results:
            title = r.get("title", "")
            body = r.get("body", "")
            lines.append(f"- {title}: {body}")

        return "\n".join(lines)

    except Exception as e:
        logger.warning(f"DuckDuckGo search failed: {e}")
        return f"Research unavailable for: {topic}"


def search_trending_topics(niches: list[str], max_results_per_niche: int = 3) -> dict[str, str]:
    """Search trending topics per niche. Returns {niche: research_text}."""
    result = {}
    for niche in niches[:5]:
        query = f"{niche} trending topics 2025 viral"
        try:
            with DDGS() as ddgs:
                results = list(ddgs.text(query, max_results=max_results_per_niche))
            if results:
                lines = [f"- {r.get('title', '')}: {r.get('body', '')}" for r in results]
                result[niche] = "\n".join(lines)
            else:
                result[niche] = f"No trending data for {niche}"
        except Exception as e:
            logger.warning(f"Trending search for {niche} failed: {e}")
            result[niche] = f"Search unavailable for {niche}"
    return result


def search_trending_youtube_urls(query: str = "trending youtube shorts viral 2025", max_results: int = 5) -> list[str]:
    """Search for YouTube URLs that might be good clip candidates."""
    urls = []
    try:
        with DDGS() as ddgs:
            results = list(ddgs.text(query, max_results=max_results * 2))
        for r in results:
            body = r.get("body", "") + " " + r.get("href", "")
            for m in YT_URL_PATTERN.findall(body):
                if m not in urls:
                    urls.append(m)
                    if len(urls) >= max_results:
                        return urls
    except Exception as e:
        logger.warning(f"YouTube URL search failed: {e}")
    return urls
