"""Unit tests for 3D space-volume projection and cluster labeling helpers."""

from types import SimpleNamespace

from src.retrieval._volume_projection import (
    angular_separation_deg,
    cluster_volume_points,
    project_space_volume,
    vector_to_radec,
)


def test_vector_to_radec_roundtrip():
    ra, dec, dist = vector_to_radec(100.0, 0.0, 0.0)
    assert ra == 0.0
    assert dec == 0.0
    assert dist == 100.0
    assert vector_to_radec(0.0, 0.0, 0.0) == (None, None, None)


def test_project_space_volume_skips_invalid_parallax_and_computes_bounds():
    rows = [
        {"source_id": "bad", "ra": 10.0, "dec": 5.0, "parallax": 0.0},
        {"source_id": "s1", "ra": 66.7, "dec": 15.8, "parallax": 20.0, "phot_g_mean_mag": 8.0, "phot_bp_mean_mag": 8.5, "phot_rp_mean_mag": 7.5},
        {"source_id": "s2", "ra": 66.8, "dec": 15.9, "parallax": 10.0, "phot_g_mean_mag": 9.0},
    ]
    points, bounds = project_space_volume(rows)
    assert [p["source_id"] for p in points] == ["s1", "s2"]
    assert points[0]["bp_rp"] == 1.0
    assert bounds["distance_pc_min"] == 50.0
    assert bounds["distance_pc_max"] == 100.0
    assert bounds["plot_distance_pc_max"] is not None


def test_cluster_volume_points_assigns_matched_region():
    points = [
        {
            "source_id": f"hy-{i}",
            "ra": 66.75 + (i % 5) * 0.05,
            "dec": 15.87 + (i // 5) * 0.05,
            "pmra": 100.0,
            "pmdec": -30.0,
            "x_pc": 17.0 + i * 0.02,
            "y_pc": 12.0,
            "z_pc": 40.0,
            "display_x_pc": 17.0 + i * 0.02,
            "display_y_pc": 12.0,
            "display_z_pc": 40.0,
            "catalog_source": "GAIA",
            "object_class": None,
        }
        for i in range(25)
    ]
    regions = [SimpleNamespace(name="Hyades", ra=66.75, dec=15.87, radius_deg=5.0)]
    clusters = cluster_volume_points(points, regions, cluster_count=1)
    assert len(clusters) == 1
    assert clusters[0]["name"] == "Hyades"
    assert clusters[0]["label_source"] == "matched_region"
    assert angular_separation_deg(clusters[0]["ra"], clusters[0]["dec"], 66.75, 15.87) < 1.0
