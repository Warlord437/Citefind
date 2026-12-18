"""
Public API for hybrid search with pagination and caching.
"""

import time
import hashlib
import logging
import threading
from typing import Dict, Any, Optional

from .config import get_config
from .retriever import create_retriever
from .metadata import add_details
from .types import SearchHit, SearchOptions
from .snippets import best_quote, make_snippet, highlight_query, truncate_snippet, clean_snippet

logger = logging.getLogger(__name__)

class SearchAPI:
    """Public search API with caching and pagination."""
    
    def __init__(self, config: Dict[str, Any] = None):
        self.config = config or get_config()
        self.retriever = create_retriever(self.config)
        self.search_config = self.config["search"]
        
        # Result cache. Entries are keyed on the index version too, so any
        # change to the index (new, changed or deleted files) invalidates them.
        self._cache = {}
        self._cache_lock = threading.Lock()
        self._cache_max_size = max(0, int(self.search_config.get("cache_size", 128)))
        self._cache_ttl = 3600
    
    def run(self, query: str, k: int = None, page: int = 1, per_page: int = 10, 
            opts: Dict[str, Any] = None) -> Dict[str, Any]:
        """
        Main search API function.
        
        Args:
            query: Search query string
            k: Maximum number of results (overrides per_page)
            page: Page number (1-based)
            per_page: Results per page
            opts: Search options (exact_match, case_sensitive, etc.)
        
        Returns:
            Dict with search results, pagination info, and metadata
        """
        start_time = time.time()
        
        k = k or self.search_config["top_k"]
        opts = opts or {}
        page = max(1, int(page or 1))
        per_page = max(1, min(int(per_page or 10), 1000))
        
        # Prepare search options
        search_opts = SearchOptions(
            exact_match=opts.get("exact_match", False),
            case_sensitive=opts.get("case_sensitive", False),
            max_results_per_file=opts.get("max_results_per_file", self.search_config["max_results_per_file"]),
            include_snippets=opts.get("include_snippets", True),
            snippet_radius=opts.get("snippet_radius", self.search_config["snippet_radius"])
        )

        # Extract filters
        filters = opts.get("filters") or {}
        expand_query = opts.get("expand_query", self.search_config.get("expand_query", False))
        
        # Check cache
        cache_key = self._generate_cache_key(query, k, page, per_page, opts)
        cached_result = self._get_cached_result(cache_key)
        
        if cached_result:
            logger.debug(f"Cache hit for query: {query}")
            cached_result["cache_hit"] = True
            self._add_details(cached_result.get("items") or [])  # a fix in Zotero shows at once
            try:
                self.retriever.catalog.insert_search_stats(
                    query=query,
                    final_results=cached_result.get("total_hits", 0),
                    duration_seconds=cached_result.get("search_time", 0),
                    cache_hit=True,
                )
            except Exception:
                pass
            return cached_result
        
        # Perform search
        try:
            scored_chunks = self.retriever.search(
                query=query,
                k=k,
                timeout=self.search_config["timeout_sec"],
                filters=filters,
                expand_query=expand_query,
                exact_match=search_opts.exact_match,
                case_sensitive=search_opts.case_sensitive,
                max_results_per_file=search_opts.max_results_per_file,
            )
            
            # Generate search hits with snippets
            min_score = self.search_config.get("min_score_threshold", 0)
            min_score_browser = self.search_config.get("min_score_browser", min_score)

            search_hits = []
            for chunk in scored_chunks:
                threshold = min_score_browser if (chunk.path or "").startswith("browser:") else min_score
                if chunk.score < threshold:
                    continue
                hit = self._create_search_hit(chunk, query, search_opts)
                search_hits.append(hit)

            # Apply pagination
            total_hits = len(search_hits)
            start_idx = (page - 1) * per_page
            end_idx = start_idx + per_page
            paginated_hits = search_hits[start_idx:end_idx]
            self._add_details(paginated_hits)
            
            # Calculate pagination info
            total_pages = (total_hits + per_page - 1) // per_page
            has_next = page < total_pages
            has_prev = page > 1
            
            # Build result
            result = {
                "query": query,
                "total_hits": total_hits,
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "has_next": has_next,
                "has_prev": has_prev,
                "items": paginated_hits,
                "search_time": time.time() - start_time,
                "cache_hit": False,
                "timestamp": int(time.time())
            }
            
            # Cache result
            self._cache_result(cache_key, result)

            # Record metrics for GraphQL/dashboard
            try:
                self.retriever.catalog.insert_search_stats(
                    query=query,
                    final_results=total_hits,
                    duration_seconds=result["search_time"],
                    cache_hit=False,
                )
            except Exception:
                pass

            return result

        except Exception as e:
            logger.error(f"Search failed for query '{query}': {e}")
            err_result = {
                "query": query,
                "total_hits": 0,
                "page": page,
                "per_page": per_page,
                "total_pages": 0,
                "has_next": False,
                "has_prev": False,
                "items": [],
                "search_time": time.time() - start_time,
                "cache_hit": False,
                "error": str(e),
                "timestamp": int(time.time())
            }
            try:
                self.retriever.catalog.insert_search_stats(
                    query=query,
                    final_results=0,
                    duration_seconds=err_result["search_time"],
                    cache_hit=False,
                )
            except Exception:
                pass
            return err_result
    
    def _add_details(self, hits) -> None:
        """Title, authors and year from Zotero or the PDF itself."""
        try:
            add_details(hits, self.retriever.catalog, self.config)
        except Exception as e:
            logger.debug(f"Could not add paper details: {e}")

    def _create_search_hit(self, chunk, query: str, opts: SearchOptions) -> SearchHit:
        """Create a SearchHit from a ScoredChunk."""
        
        # Generate snippet if requested
        snippet = ""
        context_range = (0, 0)
        
        if opts.include_snippets:
            snippet, start_pos, end_pos = make_snippet(
                chunk.text, 
                query, 
                radius=opts.snippet_radius
            )
            snippet = clean_snippet(snippet)
            snippet = truncate_snippet(snippet, max_length=200)
            context_range = (start_pos, end_pos)
            
            # Highlight query terms if not exact match mode
            if not opts.exact_match:
                snippet = highlight_query(snippet, query)
        
        # The quote and the page it is on. A chunk can run across two pages; the
        # citation names the page of the quoted sentence.
        quote = best_quote(chunk.text, query) if opts.include_snippets else ""
        page_start = getattr(chunk, "page_start", None)
        page_end = getattr(chunk, "page_end", None)
        if quote and page_start and hasattr(chunk, "page_at"):
            pos = chunk.text.find(quote.strip(".").strip())
            if pos >= 0:
                page_start = page_end = chunk.page_at(len(chunk.text[:pos].split()))

        # Determine file type (enables filtering by file_type in search)
        file_type = "unknown"
        if chunk.path:
            if chunk.path.startswith("browser:"):
                file_type = "link"
            elif chunk.path.endswith('.rtf'):
                file_type = "document"
            elif chunk.path.endswith(('.md', '.markdown')):
                file_type = "markdown"
            elif chunk.path.endswith('.pdf'):
                file_type = "pdf"
            elif chunk.path.endswith(('.txt', '.text')):
                file_type = "text"
            elif chunk.path.endswith(('.html', '.htm')):
                file_type = "html"
            elif chunk.path.endswith('.docx'):
                file_type = "document"
            elif chunk.path.endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.webp')):
                file_type = "image"
        
        return SearchHit(
            path=chunk.path,
            score=chunk.score,
            score_breakdown=chunk.score_breakdown,
            file_type=file_type,
            chunk_id=chunk.chunk_id,
            snippet=snippet,
            context_range=context_range,
            file_id=chunk.file_id,
            chunk_idx=chunk.chunk_idx,
            page_start=page_start,
            page_end=page_end,
            quote=quote,
        )
    
    def _generate_cache_key(self, query: str, k: int, page: int, per_page: int, opts: Dict[str, Any]) -> str:
        """Generate cache key for query and parameters."""
        # Create a deterministic hash of all parameters
        try:
            version = self.retriever.catalog.index_version()
        except Exception:
            version = None
        key_data = {
            "index_version": version,
            "query": query,
            "k": k,
            "page": page,
            "per_page": per_page,
            "opts": repr(sorted(opts.items())) if opts else "",
        }
        
        key_string = str(key_data)
        return hashlib.md5(key_string.encode()).hexdigest()
    
    def _get_cached_result(self, cache_key: str) -> Optional[Dict[str, Any]]:
        """Get cached result if valid."""
        with self._cache_lock:
            entry = self._cache.get(cache_key)
            if entry is None:
                return None
            if time.time() - entry["timestamp"] > self._cache_ttl:
                self._cache.pop(cache_key, None)
                return None
            return dict(entry["result"])
    
    def _cache_result(self, cache_key: str, result: Dict[str, Any]):
        """Cache search result."""
        if self._cache_max_size <= 0:
            return
        with self._cache_lock:
            if len(self._cache) >= self._cache_max_size:
                oldest_key = min(self._cache, key=lambda k: self._cache[k]["timestamp"])
                self._cache.pop(oldest_key, None)
            self._cache[cache_key] = {"result": dict(result), "timestamp": time.time()}
    
    def clear_cache(self):
        """Clear search cache."""
        with self._cache_lock:
            self._cache.clear()
        logger.info("Search cache cleared")
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        return {
            "cache_size": len(self._cache),
            "cache_max_size": self._cache_max_size,
            "cache_ttl": self._cache_ttl
        }


# Global API instance
_api_instance = None
_api_lock = threading.Lock()


def get_api(config: Dict[str, Any] = None) -> SearchAPI:
    """Get or create the process-wide API instance."""
    global _api_instance
    with _api_lock:
        if _api_instance is None:
            _api_instance = SearchAPI(config)
        return _api_instance


def clear_cache() -> None:
    """Forget cached search results, for example after the index changed."""
    with _api_lock:
        api = _api_instance
    if api is not None:
        api.clear_cache()


def reset_api() -> None:
    """Drop the process-wide API instance (used by tests and after config changes)."""
    global _api_instance
    with _api_lock:
        _api_instance = None

def run(query: str, k: int = None, page: int = 1, per_page: int = 10, 
        opts: Dict[str, Any] = None) -> Dict[str, Any]:
    """
    Convenience function for search API.
    
    This is the main entry point for the search system.
    """
    api = get_api()
    return api.run(query, k, page, per_page, opts)


if __name__ == "__main__":
    # Test the API
    api = SearchAPI()
    
    # Test search
    result = api.run("when is my rent due", k=5, page=1, per_page=3)
    
    print(f"Query: {result['query']}")
    print(f"Total hits: {result['total_hits']}")
    print(f"Page: {result['page']}/{result['total_pages']}")
    print(f"Search time: {result['search_time']:.3f}s")
    print(f"Cache hit: {result['cache_hit']}")
    print()
    
    for i, hit in enumerate(result["items"], 1):
        print(f"{i}. {hit.path} (score: {hit.score:.3f})")
        print(f"   {hit.file_type} | {hit.snippet}")
        print()
