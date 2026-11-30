"""Scientific API endpoints for TaarYa.

Provides VO-standard outputs (VOTable, CSV, JSON) and scientific
analysis tools (HR diagrams, SIMBAD cross-registration).

Every export endpoint logs provenance via ResearchProvenanceLogger,
ensuring that exported data can be traced back to exact parameters.
"""

import logging
from typing import Callable, List
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from src.api._errors import translate_backend_errors
from src.extensions.taarya_ds9 import TaarYaDS9
from src.extensions.taarya_mesa import TaarYaMESA
from src.retrieval.graph_search import GraphSearch
from src.retrieval.spatial_search import SpatialSearch
from src.utils.research_logger import ResearchProvenanceLogger
from src.utils.samp_client import TaarYaSAMPClient
from src.utils.scientific_output import (
    analyze_catalog_overlap,
    export_to_csv,
    export_to_json,
    export_to_votable,
    format_for_topcat,
    prepare_hr_diagram_payload,
)
from src.utils.simbad_validation import (
    cross_register_stars,
    filter_by_otype,
    get_otype_distribution,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["scientific"])
_samp = TaarYaSAMPClient()
_ds9 = TaarYaDS9()
_provenance = ResearchProvenanceLogger(session_id="api")

_EXPORT_FORMATS: dict[str, tuple[Callable[[List[dict]], str], str, str]] = {
    "votable": (export_to_votable, "application/xml", "taarya_results_{ra}_{dec}.xml"),
    "csv": (export_to_csv, "text/csv", "taarya_results_{ra}_{dec}.csv"),
    "json": (export_to_json, "application/json", "taarya_results_{ra}_{dec}.json"),
    "topcat": (format_for_topcat, "text/plain", "taarya_topcat_{ra}_{dec}.csv"),
}


def _cone_search_for_exports(
    ra: float,
    dec: float,
    radius_deg: float,
    limit: int,
    include_discovery: bool = True,
):
    """Run the standard cone search used by export-oriented scientific endpoints."""
    return SpatialSearch().cone_search(
        ra=ra,
        dec=dec,
        radius=radius_deg,
        limit=limit,
        include_discovery=include_discovery,
    )


def _session_headers(filename: str | None = None) -> dict[str, str]:
    headers = {"X-TaarYa-Session-Id": _provenance.session_id}
    if filename:
        headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return headers


@router.post("/interop/broadcast-star")
async def broadcast_star(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    name: str = Query("TaarYa Candidate", description="Label for the point"),
):
    """Broadcast a single coordinate to SAMP-enabled tools (Aladin, DS9)."""
    return _samp.broadcast_star(ra, dec, name)


@router.post("/interop/broadcast-table")
async def broadcast_table(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
    limit: int = Query(100, description="Maximum results"),
):
    """Broadcast a full discovery table to SAMP-enabled tools (TOPCAT, Aladin)."""
    stars = _cone_search_for_exports(
        ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=True,
    )
    if not stars:
        return {"error": "No stars found to broadcast."}
    return _samp.broadcast_table(stars, f"TaarYa_{ra}_{dec}")


@router.get("/interop/ds9-regions")
async def export_ds9_regions(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
    limit: int = Query(100, description="Maximum results"),
    include_discovery: bool = Query(True, description="Include discovery scoring"),
):
    """Export a DS9 region file for the current cone-search result set."""
    with translate_backend_errors("DS9 region export failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=include_discovery,
        )
        if not stars:
            return {"message": "No stars found in the specified region", "count": 0}

        _provenance.log_action(
            "ds9_region_export",
            {"ra": ra, "dec": dec, "radius_deg": radius_deg, "limit": limit},
            f"Exported DS9 regions for {len(stars)} stars",
            tags=["export", "ds9"],
        )
        content = _ds9.render_region_file(stars)
        return Response(
            content=content,
            media_type="text/plain",
            headers=_session_headers(f"taarya_regions_{ra}_{dec}.reg"),
        )


@router.post("/interop/ds9-load")
async def load_ds9_regions(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
    limit: int = Query(100, description="Maximum results"),
):
    """Load a cone-search region set directly into a running DS9 instance."""
    with translate_backend_errors("DS9 region load failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=True,
        )
        if not stars:
            return {"message": "No stars found in the specified region", "count": 0}

        loaded = _ds9.load_region_text(_ds9.render_region_file(stars))
        return {
            "count": len(stars),
            "ds9_running": _ds9.is_ds9_running(),
            "loaded": loaded,
        }


@router.get("/interop/aladin-link")
async def aladin_link(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
):
    """Return a deep link that opens the region in Aladin Lite."""
    target = quote(f"{ra:.6f} {dec:.6f}")
    fov = max(radius_deg * 2.0, 0.02)
    url = (
        "https://aladin.u-strasbg.fr/AladinLite/"
        f"?target={target}&fov={fov:.4f}&survey=P%2FDSS2%2Fcolor"
    )
    return {"target": {"ra": ra, "dec": dec, "radius_deg": radius_deg}, "url": url}


def _require_star(source_id: str) -> dict:
    star = SpatialSearch().coordinate_lookup(source_id)
    if not star:
        raise HTTPException(status_code=404, detail=f"Star {source_id} not found")
    return star


@router.get("/mesa/inlist/{source_id}")
async def export_mesa_inlist(
    source_id: str,
    use_hr_diagram: bool = Query(True, description="Use HR-diagram-based mass/Teff estimation"),
):
    """Export a MESA inlist for a specific star."""
    with translate_backend_errors("MESA inlist export failed", status_code=500):
        star = _require_star(source_id)
        _provenance.log_action(
            "mesa_inlist_export",
            {"source_id": source_id, "use_hr_diagram": use_hr_diagram},
            f"Generated MESA inlist for star {source_id}",
            tags=["export", "mesa"],
        )
        content = TaarYaMESA.build_inlist(star, use_hr_diagram=use_hr_diagram)
        return Response(
            content=content,
            media_type="text/plain",
            headers=_session_headers(f"taarya_{source_id}.inlist"),
        )


@router.get("/mesa/physical-params/{source_id}")
async def get_physical_params(source_id: str):
    """Return the estimated physical parameters for a star (mass, Teff, log_g, Z, BP-RP, M_G)."""
    with translate_backend_errors("Physical params estimation failed", status_code=500):
        star = _require_star(source_id)
        return {"source_id": source_id, "physical_params": TaarYaMESA.estimate_physical_params(star)}


@router.get("/mesa/cluster/{cluster_name}")
async def export_cluster_mesa_inlist(
    cluster_name: str,
    min_members: int = Query(10, description="Minimum member count to proceed"),
):
    """Export a cluster-level MESA inlist using the median HR-diagram position of cluster members."""
    with translate_backend_errors("Cluster MESA inlist export failed", status_code=500):
        members = GraphSearch().find_cluster_members(cluster_name, limit=200)
        if len(members) < min_members:
            raise HTTPException(
                status_code=404,
                detail=f"Cluster '{cluster_name}' has only {len(members)} members (need {min_members})",
            )
        content = TaarYaMESA.build_cluster_inlist(members, cluster_name)
        safe_name = cluster_name.replace(" ", "_").lower()
        return Response(
            content=content,
            media_type="text/plain",
            headers={"Content-Disposition": f'attachment; filename="taarya_cluster_{safe_name}.inlist"'},
        )


@router.get("/cone-search/export")
async def cone_search_export(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
    limit: int = Query(100, description="Maximum results"),
    format: str = Query("votable", description="Output format: votable, csv, json"),
    include_discovery: bool = Query(True, description="Include discovery scoring"),
    simbad_validate: bool = Query(False, description="Cross-register with SIMBAD"),
):
    """Cone search with scientific format export (VOTable, CSV, JSON, or TOPCAT)."""
    spec = _EXPORT_FORMATS.get(format)
    if spec is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown format: {format}. Use: votable, csv, json, or topcat",
        )
    with translate_backend_errors("Cone search export failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=include_discovery,
        )
        if not stars:
            return {"message": "No stars found in the specified region", "count": 0}

        if simbad_validate:
            logger.info("Cross-registering stars with SIMBAD...")
            stars = cross_register_stars(stars, radius_arcsec=5.0)

        _provenance.log_action(
            "cone_search_export",
            {"ra": ra, "dec": dec, "radius_deg": radius_deg, "format": format,
             "limit": limit, "simbad_validate": simbad_validate},
            f"Exported {len(stars)} stars as {format}",
            tags=["export", format],
        )

        exporter, media_type, filename_tpl = spec
        return Response(
            content=exporter(stars),
            media_type=media_type,
            headers=_session_headers(filename_tpl.format(ra=ra, dec=dec)),
        )


@router.get("/hr-diagram")
async def hr_diagram(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(1.0, description="Search radius (degrees)"),
    limit: int = Query(200, description="Maximum stars to include"),
    ascii: bool = Query(False, description="Return ASCII art version"),
):
    """Generate Hertzsprung-Russell diagram data for a stellar region."""
    with translate_backend_errors("HR diagram generation failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=True,
        )
        payload = prepare_hr_diagram_payload(
            stars, ascii_mode=ascii, session_id=_provenance.session_id,
        )
        _provenance.log_action(
            "hr_diagram",
            {"ra": ra, "dec": dec, "radius_deg": radius_deg, "ascii": ascii},
            f"Generated HR diagram with {payload['statistics']['total_stars']} stars",
            tags=["analysis", "hr_diagram"],
        )
        return payload


@router.post("/simbad/validate")
async def validate_with_simbad(
    stars: List[dict],
    radius_arcsec: float = Query(5.0, description="Match radius in arcseconds"),
):
    """Cross-register a list of stars with SIMBAD for validation."""
    with translate_backend_errors("SIMBAD validation failed", status_code=500):
        validated = cross_register_stars(stars, radius_arcsec=radius_arcsec)
        return {
            "total_stars": len(validated),
            "validated_count": sum(1 for s in validated if s.get("simbad_validated", False)),
            "population_distribution": get_otype_distribution(validated),
            "stars": validated,
        }


@router.get("/filter/by-otype")
async def filter_stars_by_otype(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
    include_types: str = Query("", description="Comma-separated list of types to include"),
    exclude_types: str = Query("Galaxy,QSO", description="Comma-separated types to exclude"),
):
    """Filter stars by SIMBAD object type after cone search."""
    with translate_backend_errors("Star filtering failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=200, include_discovery=True,
        )
        validated = cross_register_stars(stars, radius_arcsec=5.0)
        include_list = [t.strip() for t in include_types.split(",") if t.strip()] or ["Star"]
        exclude_list = [t.strip() for t in exclude_types.split(",") if t.strip()]
        filtered = filter_by_otype(validated, include_types=include_list, exclude_types=exclude_list)
        return {
            "total_found": len(filtered),
            "filters_applied": {
                "include_types": include_list,
                "exclude_types": exclude_list,
            },
            "stars": filtered,
        }


@router.get("/catalog/comparison")
async def compare_with_catalogs(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(0.5, description="Search radius (degrees)"),
):
    """Compare TaarYa catalog results with external catalog coverage."""
    with translate_backend_errors("Catalog comparison failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=100, include_discovery=True,
        )
        validated = cross_register_stars(stars, radius_arcsec=10.0)
        sources: dict[str, int] = {}
        for star in validated:
            source = star.get("catalog_source", "unknown")
            sources[source] = sources.get(source, 0) + 1
        return {
            "total_stars": len(stars),
            "with_simbad_match": sum(1 for s in validated if s.get("simbad_validated")),
            "catalog_sources": sources,
        }


@router.get("/catalog/overlap")
async def catalog_overlap_analysis(
    ra: float = Query(..., description="Right Ascension (degrees)"),
    dec: float = Query(..., description="Declination (degrees)"),
    radius_deg: float = Query(1.0, description="Search radius (degrees)"),
    match_radius_arcsec: float = Query(3.0, description="Positional match radius (arcsec)"),
    limit: int = Query(500, description="Maximum stars to analyze"),
):
    """Cross-catalog overlap analysis for a sky region."""
    with translate_backend_errors("Catalog overlap analysis failed", status_code=500):
        stars = _cone_search_for_exports(
            ra=ra, dec=dec, radius_deg=radius_deg, limit=limit, include_discovery=False,
        )
        if not stars:
            return {"message": "No stars found", "count": 0}

        _provenance.log_action(
            "catalog_overlap_analysis",
            {"ra": ra, "dec": dec, "radius_deg": radius_deg, "match_radius_arcsec": match_radius_arcsec},
            f"Analyzed catalog overlap for {len(stars)} stars",
            tags=["analysis", "cross_catalog"],
        )
        report = analyze_catalog_overlap(
            stars,
            ra=ra,
            dec=dec,
            radius_deg=radius_deg,
            match_radius_arcsec=match_radius_arcsec,
        )
        report["session_id"] = _provenance.session_id
        return report
