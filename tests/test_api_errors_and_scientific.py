"""Tests for shared API error translation and extracted scientific helpers."""

import pytest
from fastapi import HTTPException

from src.api._errors import translate_backend_errors
from src.utils.scientific_output import analyze_catalog_overlap, prepare_hr_diagram_payload


def test_translate_backend_errors_preserves_http_exception():
    with pytest.raises(HTTPException) as exc:
        with translate_backend_errors("Backend unavailable"):
            raise HTTPException(status_code=404, detail="Not found")
    assert exc.value.status_code == 404
    assert exc.value.detail == "Not found"


def test_translate_backend_errors_maps_value_error_and_unexpected_errors():
    with pytest.raises(HTTPException) as val_exc:
        with translate_backend_errors("Backend unavailable"):
            raise ValueError("Bad frame")
    assert val_exc.value.status_code == 400
    assert val_exc.value.detail == "Bad frame"

    with pytest.raises(HTTPException) as srv_exc:
        with translate_backend_errors("Star database unavailable"):
            raise RuntimeError("connection refused")
    assert srv_exc.value.status_code == 503
    assert srv_exc.value.detail == "Star database unavailable: connection refused"


def test_analyze_catalog_overlap_counts_cross_matches():
    stars = [
        {"source_id": "g1", "ra": 66.7500, "dec": 15.8700, "catalog_source": "gaia"},
        {"source_id": "m1", "ra": 66.7501, "dec": 15.8701, "catalog_source": "2mass"},
        {"source_id": "g2", "ra": 67.5000, "dec": 16.5000, "catalog_source": "GAIA"},
    ]
    report = analyze_catalog_overlap(
        stars, ra=66.75, dec=15.87, radius_deg=1.0, match_radius_arcsec=3.0
    )
    assert report["total_stars"] == 3
    assert report["catalogs"] == {"2MASS": 1, "GAIA": 2}
    assert report["pairwise_overlap"]["2MASS↔GAIA"]["matches"] == 1
    assert report["unique_per_catalog"] == {"2MASS": 0, "GAIA": 1}
    assert report["multi_catalog_detections"] == 2


def test_prepare_hr_diagram_payload_ascii_and_plotly():
    stars = [
        {"source_id": "s1", "ra": 10.0, "dec": 5.0, "parallax": 10.0, "phot_g_mean_mag": 8.0, "phot_bp_mean_mag": 8.6, "phot_rp_mean_mag": 7.6}
    ]
    ascii_payload = prepare_hr_diagram_payload(stars, ascii_mode=True, session_id="sess-1")
    assert ascii_payload["format"] == "ascii"
    assert ascii_payload["session_id"] == "sess-1"

    plotly_payload = prepare_hr_diagram_payload(stars, ascii_mode=False, session_id="sess-1")
    assert plotly_payload["format"] == "plotly"
    assert "evolutionary_tracks" in plotly_payload
