"""Paper search API routes."""
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from src.api._errors import translate_backend_errors
from src.retrieval.graph_search import GraphSearch
from src.retrieval.vector_search import VectorSearch
from src.schemas import PaperSearchResponse, PaperTopicResponse, PapersByStarResponse

router = APIRouter(prefix="/papers", tags=["Papers"])
_vector = VectorSearch()
_graph = GraphSearch()


class PaperSearchBody(BaseModel):
    """JSON body for POST /api/papers/search."""
    q: str = Field(..., min_length=3, description="Natural language search query")
    query: str | None = Field(None, description="Alias for q")
    limit: int = Field(10, ge=1, le=50)


@router.get("/search", response_model=PaperSearchResponse)
async def semantic_search(
    q: str = Query(..., min_length=3, description="Natural language search query"),
    limit: int = Query(10, ge=1, le=50, description="Max results"),
):
    """Semantic search across indexed papers using vector similarity."""
    with translate_backend_errors("Vector database unavailable"):
        results = _vector.search_similar(query_text=q, limit=limit)
    return PaperSearchResponse(query=q, count=len(results), results=results)


@router.post("/search", response_model=PaperSearchResponse)
async def semantic_search_post(body: PaperSearchBody):
    """Semantic paper search (POST with JSON body)."""
    q = body.q or body.query or ""
    with translate_backend_errors("Vector database unavailable"):
        results = _vector.search_similar(query_text=q, limit=body.limit)
    return PaperSearchResponse(query=q, count=len(results), results=results)


@router.get("/by-star/{source_id}", response_model=PapersByStarResponse)
async def papers_for_star(
    source_id: str,
    include_cluster_context: bool = Query(
        True,
        description="Include papers linked through the star's cluster membership",
    ),
):
    """Find papers that mention a specific star (via knowledge graph)."""
    with translate_backend_errors("Graph database unavailable"):
        papers = _graph.find_star_papers(
            source_id,
            include_cluster_context=include_cluster_context,
        )
    return PapersByStarResponse(source_id=source_id, count=len(papers), papers=papers)


@router.get("/topic", response_model=PaperTopicResponse)
async def papers_by_topic(
    keyword: str = Query(..., min_length=2, description="Keyword to search in titles"),
    limit: int = Query(20, ge=1, le=100),
):
    """Find papers by keyword in title/abstract (via knowledge graph)."""
    with translate_backend_errors("Graph database unavailable"):
        papers = _graph.find_papers_about_topic(keyword, limit=limit)
    return PaperTopicResponse(keyword=keyword, count=len(papers), papers=papers)
