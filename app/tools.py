"""Tools that run on your own server.

The local (Ollama) model gets all of them. Claude uses Anthropic's built-in web search
and page fetching instead, and only the memory tools from here.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from . import config, store

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "web_search",
        "description": "Search the web for current information: news, weather, prices, facts you are unsure of. "
                       "Returns titles, links and snippets. Use fetch_url to read a result in full.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The search query."},
                "kind": {"type": "string", "enum": ["web", "news"], "description": "'news' for recent news stories."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "fetch_url",
        "description": "Read the text of a public web page.",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "A full http(s) URL."}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "remember",
        "description": "Save a durable fact about the user to long-term memory, shared across all their devices.",
        "parameters": {
            "type": "object",
            "properties": {"fact": {"type": "string", "description": "One self-contained fact, e.g. 'Prefers metric units'."}},
            "required": ["fact"],
            "additionalProperties": False,
        },
    },
    {
        "name": "forget",
        "description": "Delete a long-term memory by its id (ids are listed in the system prompt or returned by remember).",
        "parameters": {
            "type": "object",
            "properties": {"memory_id": {"type": "integer"}},
            "required": ["memory_id"],
            "additionalProperties": False,
        },
    },
]

STATUS_LABELS = {"web_search": "Searching the web", "web_fetch": "Reading a page", "fetch_url": "Reading a page",
                 "remember": "Saving to memory", "forget": "Updating memory"}


def ollama_tools(names: set[str] | None = None) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["parameters"]}}
            for t in TOOL_SPECS if names is None or t["name"] in names]


def claude_tools(names: set[str]) -> list[dict[str, Any]]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"],
             "eager_input_streaming": True}
            for t in TOOL_SPECS if t["name"] in names]


async def run_tool(name: str, args: Any) -> tuple[str, bool]:
    """Returns (result_text, is_error). Model-supplied input is validated here."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return "INVALID_JSON: tool input was not valid JSON", True
    if not isinstance(args, dict):
        return "INVALID_INPUT: tool input must be an object", True
    try:
        if name == "remember":
            fact = args.get("fact")
            if not isinstance(fact, str) or not fact.strip():
                return "INVALID_INPUT: 'fact' must be a non-empty string", True
            return f"Saved as memory {store.add_memory(fact)}.", False
        if name == "forget":
            mid = args.get("memory_id")
            if isinstance(mid, str) and mid.isdigit():
                mid = int(mid)
            if not isinstance(mid, int):
                return "INVALID_INPUT: 'memory_id' must be an integer", True
            ok = store.delete_memory(mid)
            return ("Deleted." if ok else f"No memory with id {mid}."), not ok
        if name == "web_search":
            query = args.get("query")
            if not isinstance(query, str) or not query.strip():
                return "INVALID_INPUT: 'query' must be a non-empty string", True
            return await web_search(query.strip(), "news" if args.get("kind") == "news" else "web"), False
        if name == "fetch_url":
            url = args.get("url")
            if not isinstance(url, str):
                return "INVALID_INPUT: 'url' must be a string", True
            return await fetch_url(url), False
    except ToolError as e:
        return str(e), True
    except Exception as e:  # a broken tool should never crash the conversation
        return f"Tool failed: {type(e).__name__}: {e}", True
    return f"Unknown tool {name}", True


class ToolError(Exception):
    pass


# --------------------------------------------------------------------------- web search (free)


async def web_search(query: str, kind: str = "web", limit: int = 6) -> str:
    results = await (_searxng(query, kind, limit) if config.SEARXNG_URL else _duckduckgo(query, kind, limit))
    if not results:
        return "No results."
    lines = []
    for i, r in enumerate(results[:limit], 1):
        date = f" ({r['date']})" if r.get("date") else ""
        lines.append(f"{i}. {r['title']}{date}\n   {r['url']}\n   {r['snippet'][:300]}")
    return "\n".join(lines)


async def _duckduckgo(query: str, kind: str, limit: int) -> list[dict[str, str]]:
    from ddgs import DDGS  # imported lazily: only needed for the local model

    def run() -> list[dict[str, Any]]:
        with DDGS() as d:
            return list(d.news(query, max_results=limit) if kind == "news" else d.text(query, max_results=limit))

    try:
        raw = await asyncio.to_thread(run)
    except Exception as e:
        raise ToolError(f"Search failed: {e}") from e
    return [{"title": r.get("title", ""), "url": r.get("href") or r.get("url", ""),
             "snippet": r.get("body", ""), "date": r.get("date", "")} for r in raw]


async def _searxng(query: str, kind: str, limit: int) -> list[dict[str, str]]:
    params = {"q": query, "format": "json"}
    if kind == "news":
        params["categories"] = "news"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.get(f"{config.SEARXNG_URL}/search", params=params)
    if r.status_code != 200:
        raise ToolError(f"SearXNG returned {r.status_code}. Is JSON output enabled in its settings?")
    return [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", ""),
             "date": x.get("publishedDate") or ""} for x in r.json().get("results", [])[:limit]]


# --------------------------------------------------------------------------- page fetching (SSRF-safe)

MAX_PAGE_BYTES = 2_000_000
MAX_PAGE_CHARS = 12_000


async def _check_public(url: str) -> None:
    """Refuse anything that isn't a public http(s) address, so a prompt-injected page or a
    confused model can't make Jarvis read your router, cloud metadata or other private services.
    (A DNS-rebinding race remains possible in theory; the server should not hold secrets on its LAN.)"""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ToolError("Only public http(s) URLs can be fetched.")
    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, p.hostname, p.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise ToolError(f"Could not resolve {p.hostname}.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise ToolError("That address is private or local, so it can't be fetched.")


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer", "form"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "title":
            self._in_title = True
        elif tag in self.SKIP:
            self._skip += 1
        elif tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        elif not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def html_to_text(html: str) -> tuple[str, str]:
    p = _TextExtractor()
    p.feed(html)
    text = "".join(p.parts)
    lines = [ln.strip() for ln in text.splitlines()]
    return p.title.strip(), "\n".join(ln for ln in lines if ln)


async def fetch_url(url: str) -> str:
    async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=8), follow_redirects=False,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; JarvisAssistant/1.0)"}) as c:
        for _ in range(5):
            await _check_public(url)
            async with c.stream("GET", url) as r:
                if r.is_redirect and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise ToolError(f"The page returned HTTP {r.status_code}.")
                ctype = r.headers.get("content-type", "")
                body = b""
                async for chunk in r.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_PAGE_BYTES:
                        break
            break
        else:
            raise ToolError("Too many redirects.")
    text = body.decode(r.encoding or "utf-8", errors="replace")
    if "html" in ctype:
        title, text = html_to_text(text)
        text = (f"# {title}\n" if title else "") + text
    elif not (ctype.startswith("text/") or "json" in ctype or "xml" in ctype):
        raise ToolError(f"Can't read this kind of file ({ctype or 'unknown type'}).")
    if len(text) > MAX_PAGE_CHARS:
        text = text[:MAX_PAGE_CHARS] + "\n…(truncated)"
    return f"Source: {url}\n\n{text}"
