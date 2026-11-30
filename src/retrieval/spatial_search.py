"""Spatial search using PostgreSQL Q3C extension."""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from src.database import postgres_conn
from src.models import Region, Star
from src.retrieval._volume_projection import (
    apply_display_projection,
    cluster_volume_points,
    finite_float,
    nearest_region_label,
    normalize_object_class,
    project_space_volume,
)
from src.retrieval.discovery import discovery_profile, rank_discovery_candidates
from src.utils.scientific_orchestrator import ScientificOrchestrator

logger = logging.getLogger(__name__)

_STAR_SELECT_COLUMNS = """
    source_id, ra, dec, parallax, pmra, pmdec,
    phot_g_mean_mag, phot_bp_mean_mag, phot_rp_mean_mag, ruwe,
    catalog_source, object_class
"""


class SpatialSearch:
    """Q3C-powered spatial queries on the stars catalog."""

    def _dedupe_stars(
        self,
        stars: List[Dict[str, Any]],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """Collapse duplicated catalog rows before returning them."""
        unique_stars: List[Dict[str, Any]] = []
        seen = set()
        duplicate_count = 0

        for star in stars:
            key = (
                round(finite_float(star.get("ra")) or 0.0, 8),
                round(finite_float(star.get("dec")) or 0.0, 8),
                round(finite_float(star.get("parallax")) or 0.0, 6) if finite_float(star.get("parallax")) is not None else None,
                round(finite_float(star.get("phot_g_mean_mag")) or 0.0, 6) if finite_float(star.get("phot_g_mean_mag")) is not None else None,
                round(finite_float(star.get("phot_bp_mean_mag")) or 0.0, 6) if finite_float(star.get("phot_bp_mean_mag")) is not None else None,
                round(finite_float(star.get("phot_rp_mean_mag")) or 0.0, 6) if finite_float(star.get("phot_rp_mean_mag")) is not None else None,
                star.get("catalog_source"),
            )
            if key in seen:
                duplicate_count += 1
                continue
            seen.add(key)
            unique_stars.append(star)
            if len(unique_stars) >= limit:
                break

        if duplicate_count > 0:
            logger.warning("Deduplicated %d repeated star rows from query results", duplicate_count)

        return unique_stars

    def _apply_display_projection(
        self,
        points: List[Dict[str, Any]],
        bounds: Dict[str, Optional[float]],
    ) -> None:
        apply_display_projection(points, bounds)

    def _nearest_region_label(self, ra: Optional[float], dec: Optional[float]):
        if ra is None or dec is None:
            return "ML Cluster", "inferred"
        postgres_conn.connect()
        with postgres_conn.session() as session:
            regions = session.query(Region).all()
        return nearest_region_label(ra, dec, regions)

    def _cluster_points(
        self,
        points: List[Dict[str, Any]],
        cluster_count: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        postgres_conn.connect()
        with postgres_conn.session() as session:
            named_regions = session.query(Region).all()
        return cluster_volume_points(points, named_regions, cluster_count=cluster_count)

    def _run_cone_query(
        self,
        *,
        query_type: str,
        ra: float,
        dec: float,
        radius: float,
        unit: str,
        frame: str,
        limit: int,
        mag_limit: Optional[float] = None,
        min_parallax: Optional[float] = None,
        include_discovery: bool = False,
    ) -> List[Dict[str, Any]]:
        ra_icrs, dec_icrs = ScientificOrchestrator.parse_coordinates(ra, dec, frame)
        radius_deg = ScientificOrchestrator.parse_radius(radius, unit)

        conditions = ["q3c_radial_query(ra, dec, :center_ra, :center_dec, :radius)"]
        params: Dict[str, Any] = {
            "center_ra": ra_icrs,
            "center_dec": dec_icrs,
            "radius": radius_deg,
            "fetch_limit": max(limit, min(limit * 5, 2000)),
        }
        if mag_limit is not None:
            conditions.append("phot_g_mean_mag <= :mag_limit")
            params["mag_limit"] = mag_limit
        if min_parallax is not None:
            conditions.append("parallax >= :min_parallax")
            params["min_parallax"] = min_parallax

        where_clause = " AND ".join(conditions)
        query_str = f"""
            SELECT {_STAR_SELECT_COLUMNS},
                   q3c_dist(ra, dec, :center_ra, :center_dec) AS angular_distance
            FROM stars
            WHERE {where_clause}
            ORDER BY angular_distance
            LIMIT :fetch_limit
        """

        postgres_conn.connect()
        with postgres_conn.session() as session:
            rows = session.execute(text(query_str), params).mappings().all()
            stars = self._dedupe_stars([dict(row) for row in rows], limit=limit)

        prov_params: Dict[str, Any] = {
            "ra": ra,
            "dec": dec,
            "radius": radius,
            "unit": unit,
            "frame": frame,
        }
        if mag_limit is not None:
            prov_params["mag_limit"] = mag_limit
        if min_parallax is not None:
            prov_params["min_parallax"] = min_parallax

        provenance = ScientificOrchestrator.create_provenance(query_type, prov_params, query_str)
        for star in stars:
            star["_provenance"] = provenance
            ScientificOrchestrator.format_star_with_units(star)

        if include_discovery:
            profile = discovery_profile("balanced")
            for star in stars:
                score = 0.0
                reasons: List[str] = []
                if star.get("is_transient"):
                    score += 15.0
                    reasons.append(f"Active Transient Alert ({star.get('alert_name')})")

                ruwe = finite_float(star.get("ruwe"))
                if ruwe and ruwe >= 1.4:
                    score += profile["ruwe_elevated"]
                    reasons.append(f"Elevated RUWE ({ruwe:.2f})")

                bp = finite_float(star.get("phot_bp_mean_mag"))
                rp = finite_float(star.get("phot_rp_mean_mag"))
                if bp is not None and rp is not None:
                    bp_rp = bp - rp
                    if bp_rp <= -0.1 or bp_rp >= 2.8:
                        score += profile["color_extreme"]
                        reasons.append(f"Extreme color (BP-RP={bp_rp:.2f})")

                star["discovery_score"] = round(score, 1)
                star["discovery_reasons"] = reasons

            stars.sort(key=lambda item: item.get("discovery_score", 0), reverse=True)

        return [self._sanitize_star(star) for star in stars]

    def cone_search(
        self,
        ra: float,
        dec: float,
        radius: float,
        unit: str = "deg",
        frame: str = "icrs",
        limit: int = 100,
        include_discovery: bool = False,
    ) -> List[Dict[str, Any]]:
        """Find all stars within a cone around given coordinates (multi-frame support)."""
        logger.info("Cone search: %s %s (%s), radius=%s %s", ra, dec, frame, radius, unit)
        stars = self._run_cone_query(
            query_type="cone_search",
            ra=ra,
            dec=dec,
            radius=radius,
            unit=unit,
            frame=frame,
            limit=limit,
            include_discovery=include_discovery,
        )
        logger.info("Found %d stars in cone", len(stars))
        return stars

    def radial_search(
        self,
        ra: float,
        dec: float,
        radius: float,
        unit: str = "deg",
        frame: str = "icrs",
        mag_limit: Optional[float] = None,
        min_parallax: Optional[float] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Cone search with optional magnitude and parallax filters (multi-frame)."""
        stars = self._run_cone_query(
            query_type="radial_search",
            ra=ra,
            dec=dec,
            radius=radius,
            unit=unit,
            frame=frame,
            limit=limit,
            mag_limit=mag_limit,
            min_parallax=min_parallax,
        )
        logger.info("Radial search: %d stars (mag<=%s, plx>=%s)", len(stars), mag_limit, min_parallax)
        return stars

    def coordinate_lookup(self, source_id: str) -> Optional[Dict[str, Any]]:
        """Get a single star by its Gaia source ID."""
        postgres_conn.connect()
        with postgres_conn.session() as session:
            star = session.query(Star).filter(Star.source_id == source_id).first()
            if star is None:
                return None
            return {
                "source_id": star.source_id,
                "ra": finite_float(star.ra),
                "dec": finite_float(star.dec),
                "parallax": finite_float(star.parallax),
                "pmra": finite_float(star.pmra),
                "pmdec": finite_float(star.pmdec),
                "phot_g_mean_mag": finite_float(star.phot_g_mean_mag),
                "phot_bp_mean_mag": finite_float(star.phot_bp_mean_mag),
                "phot_rp_mean_mag": finite_float(star.phot_rp_mean_mag),
                "ruwe": finite_float(star.ruwe),
                "catalog_source": star.catalog_source,
                "object_class": normalize_object_class(getattr(star, "object_class", None)),
            }

    def nearby_stars(
        self,
        source_id: str,
        radius_deg: float = 0.1,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Find stars near a known star (excluding the source star)."""
        star = self.coordinate_lookup(source_id)
        if star is None:
            logger.warning("Star %s not found", source_id)
            return []
        results = self.cone_search(
            ra=star["ra"],
            dec=star["dec"],
            radius=radius_deg,
            limit=limit + 1,
        )
        return [s for s in results if s["source_id"] != source_id][:limit]

    def count_in_region(self, ra: float, dec: float, radius_deg: float) -> int:
        """Count stars in a region without returning data."""
        postgres_conn.connect()
        query = text("""
            SELECT COUNT(*) as cnt
            FROM stars
            WHERE q3c_radial_query(ra, dec, :ra, :dec, :radius)
        """)
        with postgres_conn.session() as session:
            return int(session.execute(query, {"ra": ra, "dec": dec, "radius": radius_deg}).scalar() or 0)

    def space_volume(
        self,
        limit: int = 8000,
        min_parallax: Optional[float] = None,
        mag_limit: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Return stars projected into Cartesian space for 3D visualization."""
        postgres_conn.connect()

        filters = ["parallax > 0"]
        params: Dict[str, Any] = {"limit": limit}
        if min_parallax is not None:
            filters.append("parallax >= :min_parallax")
            params["min_parallax"] = min_parallax
        if mag_limit is not None:
            filters.append("phot_g_mean_mag <= :mag_limit")
            params["mag_limit"] = mag_limit

        query = text(f"""
            SELECT {_STAR_SELECT_COLUMNS}
            FROM stars
            WHERE {' AND '.join(filters)}
            ORDER BY COALESCE(phot_g_mean_mag, 99.0), parallax DESC, source_id
            LIMIT :limit
        """)
        with postgres_conn.session() as session:
            rows = [dict(row) for row in session.execute(query, params).mappings().all()]

        points, bounds = project_space_volume(rows)
        return {
            "count": len(points),
            "points": points,
            "bounds": bounds,
            "filters": {
                "limit": limit,
                "min_parallax": min_parallax,
                "mag_limit": mag_limit,
            },
        }

    def ml_clusters(
        self,
        limit: int = 4000,
        min_parallax: Optional[float] = None,
        mag_limit: Optional[float] = None,
        cluster_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Return data-driven clusters derived from the current 3D volume sample."""
        volume = self.space_volume(
            limit=limit,
            min_parallax=min_parallax,
            mag_limit=mag_limit,
        )
        clusters = self._cluster_points(volume["points"], cluster_count=cluster_count)
        return {
            "count": len(clusters),
            "clusters": clusters,
            "filters": {
                "limit": limit,
                "min_parallax": min_parallax,
                "mag_limit": mag_limit,
                "cluster_count": cluster_count,
            },
        }

    def catalog_summary(self) -> List[Dict[str, Any]]:
        """Return counts per catalog for discovery and comparison views."""
        postgres_conn.connect()
        query = text("""
            SELECT COALESCE(NULLIF(TRIM(catalog_source), ''), 'UNKNOWN') AS catalog_source,
                   COUNT(*) AS count
            FROM stars
            GROUP BY COALESCE(NULLIF(TRIM(catalog_source), ''), 'UNKNOWN')
            ORDER BY COUNT(*) DESC, catalog_source
        """)
        with postgres_conn.session() as session:
            rows = session.execute(query).mappings().all()
        return [{"catalog_source": row["catalog_source"], "count": int(row["count"])} for row in rows]

    def discovery_candidates(
        self,
        limit: int = 15,
        pool_limit: int = 3000,
        radius_deg: float = 0.08,
        mode: str = "balanced",
    ) -> Dict[str, Any]:
        """Score potentially unusual objects for the Discovery Mode panel."""
        postgres_conn.connect()
        select_cols = f"{_STAR_SELECT_COLUMNS}, parallax_error, pmra_error, pmdec_error"
        gaia_query = text(f"""
            SELECT {select_cols}
            FROM stars
            WHERE ra IS NOT NULL AND dec IS NOT NULL
              AND UPPER(COALESCE(catalog_source, 'GAIA')) = 'GAIA'
            ORDER BY
                COALESCE(phot_g_mean_mag, 99.0),
                CASE WHEN parallax IS NULL THEN -1 ELSE parallax END DESC,
                source_id
            LIMIT :gaia_limit
        """)
        other_query = text(f"""
            SELECT {select_cols}
            FROM stars
            WHERE ra IS NOT NULL AND dec IS NOT NULL
              AND UPPER(COALESCE(catalog_source, 'GAIA')) <> 'GAIA'
            ORDER BY
                COALESCE(phot_g_mean_mag, 99.0),
                CASE WHEN parallax IS NULL THEN -1 ELSE parallax END DESC,
                source_id
        """)

        with postgres_conn.session() as session:
            gaia_rows = session.execute(gaia_query, {"gaia_limit": pool_limit}).mappings().all()
            other_rows = session.execute(other_query).mappings().all()

        rows = [dict(r) for r in gaia_rows] + [dict(r) for r in other_rows]
        return rank_discovery_candidates(
            rows,
            limit=limit,
            pool_limit=pool_limit,
            radius_deg=radius_deg,
            mode=mode,
            catalog_summary=self.catalog_summary(),
        )

    def compute_local_density(self, ra: float, dec: float, radius: float = 0.5) -> float:
        """Estimate local stellar surface density in stars/deg^2."""
        stars = self.cone_search(ra, dec, radius, limit=1000)
        area = math.pi * (radius ** 2)
        return len(stars) / area if area > 0 else 0.0

    def is_density_anomaly(self, star: Dict[str, Any], neighborhood_radius: float = 1.0) -> Dict[str, Any]:
        """Check if a star resides in a significant density peak relative to its neighborhood."""
        ra, dec = star.get("ra"), star.get("dec")
        local_d = self.compute_local_density(ra, dec, 0.1)
        neighborhood_d = self.compute_local_density(ra, dec, neighborhood_radius)
        ratio = local_d / neighborhood_d if neighborhood_d > 0 else 1.0
        return {
            "local_density": round(local_d, 1),
            "neighborhood_density": round(neighborhood_d, 1),
            "density_ratio": round(ratio, 2),
            "is_peak": ratio > 3.0,
        }

    def _sanitize_star(self, star: Dict[str, Any]) -> Dict[str, Any]:
        """Return a copy of a star row with non-finite floats converted to None."""
        cleaned = dict(star)
        for key, val in cleaned.items():
            if isinstance(val, float) and not math.isfinite(val):
                cleaned[key] = None
        return cleaned
