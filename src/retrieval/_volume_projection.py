"""Pure geometry, 3D Cartesian projection, and clustering for sky volumes."""

from __future__ import annotations

from collections import Counter
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np


def finite_float(value: Any) -> Optional[float]:
    """Convert numeric input to a finite float or None."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def normalize_object_class(value: Any) -> Optional[str]:
    """Normalize optional object class labels for display and scoring."""
    if value is None:
        return None
    text_val = str(value).strip()
    if not text_val:
        return None
    return " ".join(text_val.replace("_", " ").replace("/", " ").split()).upper()


def percentile(values: Sequence[float], fraction: float) -> Optional[float]:
    """Return a linear-interpolated percentile for numeric values."""
    if not values:
        return None
    if len(values) == 1:
        return float(values[0])
    clamped = min(max(fraction, 0.0), 1.0)
    ordered = sorted(float(v) for v in values)
    index = clamped * (len(ordered) - 1)
    lower = int(math.floor(index))
    upper = int(math.ceil(index))
    if lower == upper:
        return ordered[lower]
    weight = index - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def vector_to_radec(
    x: float, y: float, z: float
) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """Convert a Cartesian vector back to (RA, Dec, radial_distance)."""
    distance = math.sqrt(x * x + y * y + z * z)
    if distance <= 0:
        return None, None, None
    ra = (math.degrees(math.atan2(z, x)) + 360.0) % 360.0
    dec = math.degrees(math.asin(max(-1.0, min(1.0, y / distance))))
    return ra, dec, distance


def angular_separation_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    """Return angular separation on the celestial sphere in degrees."""
    ra1_rad = math.radians(ra1)
    dec1_rad = math.radians(dec1)
    ra2_rad = math.radians(ra2)
    dec2_rad = math.radians(dec2)
    cos_sep = (
        math.sin(dec1_rad) * math.sin(dec2_rad)
        + math.cos(dec1_rad) * math.cos(dec2_rad) * math.cos(ra1_rad - ra2_rad)
    )
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_sep))))


def _update_bounds(bounds: Dict[str, Optional[float]], prefix_vals: Dict[str, float]) -> None:
    for key, val in prefix_vals.items():
        min_key = f"{key}_min"
        max_key = f"{key}_max"
        bounds[min_key] = val if bounds[min_key] is None else min(bounds[min_key], val)
        bounds[max_key] = val if bounds[max_key] is None else max(bounds[max_key], val)


def apply_display_projection(
    points: List[Dict[str, Any]],
    bounds: Dict[str, Optional[float]],
) -> None:
    """Compress radial depth for visualization so distant outliers do not form spikes."""
    distances = [
        dist
        for point in points
        if (dist := finite_float(point.get("distance_pc"))) is not None
    ]
    if not distances:
        for axis in ("x", "y", "z", "distance_pc"):
            bounds[f"plot_{axis}_min"] = bounds[f"{axis}_min"]
            bounds[f"plot_{axis}_max"] = bounds[f"{axis}_max"]
        return

    far_cap = max(percentile(distances, 0.96) or max(distances), min(distances))
    anchor = max(percentile(distances, 0.55) or far_cap, 25.0)
    denom = math.log1p(max(far_cap / anchor, 1.0))

    plot_bounds: Dict[str, Optional[float]] = {
        f"plot_{axis}_{edge}": None
        for axis in ("x", "y", "z", "distance_pc")
        for edge in ("min", "max")
    }

    for point in points:
        x_pc = finite_float(point.get("x_pc")) or 0.0
        y_pc = finite_float(point.get("y_pc")) or 0.0
        z_pc = finite_float(point.get("z_pc")) or 0.0
        distance_pc = finite_float(point.get("distance_pc")) or math.sqrt(
            x_pc * x_pc + y_pc * y_pc + z_pc * z_pc
        )
        if distance_pc <= 0:
            point["display_x_pc"] = 0.0
            point["display_y_pc"] = 0.0
            point["display_z_pc"] = 0.0
            point["display_distance_pc"] = 0.0
            continue

        capped = min(distance_pc, far_cap)
        compressed_ratio = math.log1p(capped / anchor) / denom if denom > 0 else 1.0
        display_distance = compressed_ratio * far_cap
        factor = display_distance / distance_pc
        display_x = x_pc * factor
        display_y = y_pc * factor
        display_z = z_pc * factor

        point["display_x_pc"] = display_x
        point["display_y_pc"] = display_y
        point["display_z_pc"] = display_z
        point["display_distance_pc"] = display_distance

        _update_bounds(
            plot_bounds,
            {
                "plot_x": display_x,
                "plot_y": display_y,
                "plot_z": display_z,
                "plot_distance_pc": display_distance,
            },
        )

    bounds.update(plot_bounds)


def project_space_volume(rows: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Optional[float]]]:
    """Project positive-parallax star rows to Cartesian 3D coordinates and bounds."""
    points: List[Dict[str, Any]] = []
    bounds: Dict[str, Optional[float]] = {
        f"{axis}_{edge}": None
        for axis in ("x", "y", "z", "distance_pc")
        for edge in ("min", "max")
    }

    for row in rows:
        parallax = finite_float(row.get("parallax"))
        ra = finite_float(row.get("ra"))
        dec = finite_float(row.get("dec"))
        if parallax is None or parallax <= 0 or ra is None or dec is None:
            continue

        distance_pc = 1000.0 / parallax
        ra_rad = math.radians(ra)
        dec_rad = math.radians(dec)
        cos_dec = math.cos(dec_rad)
        x_pc = distance_pc * cos_dec * math.cos(ra_rad)
        y_pc = distance_pc * math.sin(dec_rad)
        z_pc = distance_pc * cos_dec * math.sin(ra_rad)

        bp = finite_float(row.get("phot_bp_mean_mag"))
        rp = finite_float(row.get("phot_rp_mean_mag"))
        bp_rp = (bp - rp) if bp is not None and rp is not None else None

        points.append({
            "source_id": row["source_id"],
            "ra": ra,
            "dec": dec,
            "parallax": parallax,
            "pmra": finite_float(row.get("pmra")),
            "pmdec": finite_float(row.get("pmdec")),
            "distance_pc": distance_pc,
            "distance_ly": distance_pc * 3.26156,
            "x_pc": x_pc,
            "y_pc": y_pc,
            "z_pc": z_pc,
            "phot_g_mean_mag": finite_float(row.get("phot_g_mean_mag")),
            "phot_bp_mean_mag": bp,
            "phot_rp_mean_mag": rp,
            "bp_rp": bp_rp,
            "ruwe": finite_float(row.get("ruwe")),
            "catalog_source": row.get("catalog_source"),
            "object_class": normalize_object_class(row.get("object_class")),
        })
        _update_bounds(bounds, {"x": x_pc, "y": y_pc, "z": z_pc, "distance_pc": distance_pc})

    apply_display_projection(points, bounds)
    return points, bounds


def nearest_region_label(
    ra: Optional[float],
    dec: Optional[float],
    regions: Sequence[Any],
) -> Tuple[str, str]:
    """Match a cluster centroid against known named sky regions."""
    if ra is None or dec is None:
        return "ML Cluster", "inferred"

    best_name = "ML Cluster"
    best_source = "inferred"
    best_sep: Optional[float] = None
    for region in regions:
        sep = angular_separation_deg(ra, dec, float(region.ra), float(region.dec))
        threshold = max(float(getattr(region, "radius_deg", 0.0) or 0.0) * 1.9, 4.0)
        if sep <= threshold and (best_sep is None or sep < best_sep):
            best_sep = sep
            best_name = region.name
            best_source = "matched_region"
    return best_name, best_source


def _cluster_sky_center(members: Sequence[Dict[str, Any]], centroid_xyz: Tuple[float, float, float]) -> Tuple[Optional[float], Optional[float]]:
    unit_vectors = []
    for point in members:
        ra_val = finite_float(point.get("ra"))
        dec_val = finite_float(point.get("dec"))
        if ra_val is None or dec_val is None:
            continue
        ra_rad = math.radians(ra_val)
        dec_rad = math.radians(dec_val)
        cos_dec = math.cos(dec_rad)
        unit_vectors.append((cos_dec * math.cos(ra_rad), math.sin(dec_rad), cos_dec * math.sin(ra_rad)))

    if unit_vectors:
        arr = np.array(unit_vectors, dtype=float)
        ra, dec, _ = vector_to_radec(*arr.mean(axis=0))
        return ra, dec
    ra, dec, _ = vector_to_radec(*centroid_xyz)
    return ra, dec


def cluster_volume_points(
    points: Sequence[Dict[str, Any]],
    named_regions: Sequence[Any],
    cluster_count: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Create deterministic data-driven clusters for the 3D fog layer."""
    usable = [point for point in points if point.get("display_x_pc") is not None]
    if len(usable) < 3:
        return []

    pm_values = [
        abs(val)
        for point in usable
        for key in ("pmra", "pmdec")
        if (val := finite_float(point.get(key))) is not None
    ]
    pm_scale = max(percentile(pm_values, 0.75) or 1.0, 1.0)

    features = np.array(
        [
            [
                float(point.get("display_x_pc") or 0.0),
                float(point.get("display_y_pc") or 0.0),
                float(point.get("display_z_pc") or 0.0),
                ((finite_float(point.get("pmra")) or 0.0) / pm_scale) * 0.18,
                ((finite_float(point.get("pmdec")) or 0.0) / pm_scale) * 0.18,
            ]
            for point in usable
        ],
        dtype=float,
    )

    k = max(1, min(cluster_count or 3, features.shape[0]))
    centroid_indices: List[int] = [int(np.argmax(np.linalg.norm(features[:, :3], axis=1)))]
    while len(centroid_indices) < k:
        chosen = features[centroid_indices]
        dist2 = np.min(np.sum((features[:, None, :] - chosen[None, :, :]) ** 2, axis=2), axis=1)
        next_index = int(np.argmax(dist2))
        if next_index in centroid_indices:
            break
        centroid_indices.append(next_index)

    centroids = features[centroid_indices].copy()
    assignments = np.zeros(features.shape[0], dtype=int)
    for _ in range(12):
        dist2 = np.sum((features[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        new_assignments = np.argmin(dist2, axis=1)
        if np.array_equal(new_assignments, assignments):
            break
        assignments = new_assignments
        for idx in range(len(centroids)):
            members_x = features[assignments == idx]
            if len(members_x):
                centroids[idx] = members_x.mean(axis=0)

    min_cluster_size = max(18, int(len(usable) * 0.025))
    clusters: List[Dict[str, Any]] = []
    for cluster_idx in range(len(centroids)):
        member_indices = np.where(assignments == cluster_idx)[0]
        if len(member_indices) < min_cluster_size:
            continue

        members = [usable[int(idx)] for idx in member_indices]
        cx = float(np.mean([float(p.get("x_pc") or 0.0) for p in members]))
        cy = float(np.mean([float(p.get("y_pc") or 0.0) for p in members]))
        cz = float(np.mean([float(p.get("z_pc") or 0.0) for p in members]))
        dx = float(np.mean([float(p.get("display_x_pc") or 0.0) for p in members]))
        dy = float(np.mean([float(p.get("display_y_pc") or 0.0) for p in members]))
        dz = float(np.mean([float(p.get("display_z_pc") or 0.0) for p in members]))

        ra, dec = _cluster_sky_center(members, (cx, cy, cz))
        _, _, centroid_distance = vector_to_radec(cx, cy, cz)

        spreads = [
            math.sqrt(
                (float(p.get("display_x_pc") or 0.0) - dx) ** 2
                + (float(p.get("display_y_pc") or 0.0) - dy) ** 2
                + (float(p.get("display_z_pc") or 0.0) - dz) ** 2
            )
            for p in members
        ]
        spread = sum(spreads) / len(spreads) if spreads else 0.0

        clusters.append({
            "count": len(members),
            "ra": ra,
            "dec": dec,
            "distance_pc": centroid_distance,
            "centroid_x_pc": cx,
            "centroid_y_pc": cy,
            "centroid_z_pc": cz,
            "display_x_pc": dx,
            "display_y_pc": dy,
            "display_z_pc": dz,
            "fog_radius": max(spread * 1.65, 6.0),
            "suggested_zoom": max(1.6, min(18.0, 10.5 / max(spread, 0.8))),
            "dominant_catalogs": [
                catalog
                for catalog, _ in Counter(
                    str(p.get("catalog_source") or "UNKNOWN").strip().upper()
                    for p in members
                ).most_common(3)
            ],
            "dominant_object_classes": [
                label
                for label, _ in Counter(
                    normalize_object_class(p.get("object_class")) or "UNCLASSIFIED"
                    for p in members
                ).most_common(3)
            ],
            "_region_scores": {
                region.name: sum(
                    1
                    for point in members
                    if angular_separation_deg(
                        float(point.get("ra") or 0.0),
                        float(point.get("dec") or 0.0),
                        float(region.ra),
                        float(region.dec),
                    ) <= max(float(region.radius_deg or 0.0) * 1.7, 3.0)
                )
                for region in named_regions
            },
        })

    clusters.sort(key=lambda item: -item["count"])
    used_region_names = set()
    finalized: List[Dict[str, Any]] = []
    for index, cluster in enumerate(clusters, start=1):
        region_scores = cluster.pop("_region_scores", {})
        matched_name = None
        matched_score = 0
        for region_name, score in sorted(region_scores.items(), key=lambda item: (-item[1], item[0])):
            if region_name in used_region_names:
                continue
            if score >= max(12, int(cluster["count"] * 0.24)):
                matched_name = region_name
                matched_score = score
                break

        cluster["id"] = f"cluster-{index}"
        cluster["name"] = matched_name or f"ML Cluster {index}"
        cluster["label_source"] = "matched_region" if matched_name else "inferred"
        if matched_name:
            used_region_names.add(matched_name)
        cluster["match_score"] = matched_score
        finalized.append(cluster)

    return finalized
