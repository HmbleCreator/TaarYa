#!/usr/bin/env python3
"""
TaarYa time-domain harness (v1 slice)

Supports both:
  1. Synthetic light-curve mode (offline, reproducible, fast benchmark)
  2. Real TESS light-curve cache mode (--tic <id> with MAST disk cache)

Stages evaluated:
  1. Null calibration   -> detection threshold chosen on null set A, false-alarm
                           rate then measured on an INDEPENDENT null set B.
  2. Injection-recovery -> completeness over a (period x depth) grid with CIs,
                           injected into synthetic or real TESS baseline light curves.
  3. False positives    -> injected eclipsing binaries must not reach CANDIDATE.
  4. Blind prediction   -> ephemeris fit on sectors 0-1, hash-committed, then
                           scored on held-out sector 2 against a random-phase null.
                           Also run on null stars to check the test itself is calibrated.
  5. Leak guard         -> held-out sector cannot be read before a commit exists.
  6. Gaia Q3C vetting   -> checks local PostgreSQL/Q3C for nearby aperture companions
                           and RUWE astrometric excess noise.

Claim ladder (the pipeline can never emit a label above what the evidence supports):
  NOISE < SIGNAL < CANDIDATE < VETTED_CANDIDATE   (nothing above this is automatable)
"""
import argparse
import dataclasses as dc
import enum
import hashlib
import json
import logging
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy.ndimage import median_filter
from astropy.timeseries import BoxLeastSquares

logger = logging.getLogger("taarya.harness")

DEFAULT_SYNTH_CADENCE = 10.0 / 1440.0   # days (10-min cadence for synthetic fast run)
DEFAULT_SECTOR_LEN = 27.0
SYNTH_SECTOR_STARTS = [0.0, 730.0, 1460.0]


# ----------------------------------------------------------------- claim ladder
class Claim(enum.IntEnum):
    NOISE = 0
    SIGNAL = 1             # BLS peak above calibrated threshold
    CANDIDATE = 2          # ... and passes all transit vetters
    VETTED_CANDIDATE = 3   # ... and blind prediction on held-out data, p < alpha


# ----------------------------------------------------------------- models & signals
def trapezoid(t: np.ndarray, P: float, t0: float, depth: float, dur: float, ingress: float = 0.15) -> np.ndarray:
    """Generate a periodic trapezoidal transit signal."""
    ph = np.abs(((t - t0 + P / 2.0) % P) - P / 2.0)
    half, ing = dur / 2.0, dur * ingress
    out = np.zeros_like(t)
    out[ph <= half - ing] = depth
    ramp = (ph > half - ing) & (ph < half)
    out[ramp] = depth * (half - ph[ramp]) / ing
    return out


def synth_sector(rng: np.random.Generator, start: float, noise_ppm: float = 600.0,
                 var_ppm: float = 1500.0, signals: Tuple[dict, ...] = ()) -> Tuple[np.ndarray, np.ndarray]:
    """Generate a synthetic 27-day sector with stellar variation, red noise, and optional signals."""
    t = start + np.arange(0, DEFAULT_SECTOR_LEN, DEFAULT_SYNTH_CADENCE)
    t = t[~((t - start > 13.2) & (t - start < 14.2))]          # mid-sector gap
    var = var_ppm * 1e-6 * np.sin(2 * np.pi * (t - start) / rng.uniform(2, 12) + rng.uniform(0, 6.28))
    red = np.zeros_like(t)
    for i in range(1, len(t)):                                  # AR(1) red noise
        red[i] = 0.98 * red[i - 1] + rng.normal(0, 60e-6)
    f = 1.0 + var + red + rng.normal(0, noise_ppm * 1e-6, len(t))
    for s in signals:
        f -= trapezoid(t, **s)
    return t, f


def planet(rng: np.random.Generator, P: float, depth_ppm: float, t0_ref: Optional[float] = None) -> dict:
    dur = 0.12 * (P / 3.0) ** (1.0 / 3.0)
    t0 = rng.uniform(0, P) if t0_ref is None else t0_ref
    return dict(P=P, t0=t0, depth=depth_ppm * 1e-6, dur=dur)


def eclipsing_binary(rng: np.random.Generator, P: float, depth_ppm: float) -> List[dict]:
    p = planet(rng, P, depth_ppm)
    sec = dict(p, t0=p["t0"] + P / 2.0, depth=0.5 * p["depth"])
    return [p, sec]


def block_shuffle(rng: np.random.Generator, f: np.ndarray, lo: int = 48, hi: int = 120) -> np.ndarray:
    """
    Null: shuffle blocks to destroy coherent periodicity while preserving
    local noise distribution, non-Gaussian tails, and stellar activity.
    Block length and offset are randomized per call.
    """
    if len(f) <= hi:
        return rng.permutation(f)
    block = int(rng.integers(lo, hi))
    g = np.roll(f, int(rng.integers(0, block)))
    nb = len(g) // block
    order = rng.permutation(nb)
    parts = [g[o * block:(o + 1) * block] for o in order] + [g[nb * block:]]
    return np.concatenate(parts)


# ----------------------------------------------------------------- pipeline
def detrend(t: np.ndarray, f: np.ndarray, window_days: float = 1.0) -> np.ndarray:
    """
    Cadence-adaptive median-filter detrending.
    Automatically determines filter window based on median sampling interval dt.
    """
    dt = float(np.median(np.diff(t))) if len(t) > 1 else DEFAULT_SYNTH_CADENCE
    dt = max(dt, 1e-5)
    w = int(window_days / dt) | 1
    w = max(5, min(w, len(f) - (1 if len(f) % 2 == 0 else 2)))
    trend = median_filter(f, size=w, mode="nearest")
    flat = f / trend
    sd = 1.4826 * np.median(np.abs(flat - np.median(flat)))
    return np.clip(flat, None, 1.0 + 4.0 * sd)                 # clip upward outliers only


def detect(t: np.ndarray, f: np.ndarray, pmin: float = 0.8, pmax: float = 13.0, num_periods: int = 3500) -> Tuple[dict, np.ndarray]:
    """Run BoxLeastSquares period search and return best candidate parameters + detrended flux."""
    flat = detrend(t, f)
    periods = np.exp(np.linspace(np.log(pmin), np.log(pmax), num_periods))
    durs = np.array([0.05, 0.09, 0.13, 0.19])
    r = BoxLeastSquares(t, flat).power(periods, durs, objective="snr")
    k = int(np.argmax(r.power))
    sde = float((r.power[k] - r.power.mean()) / (r.power.std() + 1e-12))
    return dict(P=float(r.period[k]), t0=float(r.transit_time[k]), dur=float(r.duration[k]),
                depth=float(r.depth[k]), sde=sde), flat


def _stat(t: np.ndarray, flat: np.ndarray, P: float, t0: float, dur: float) -> Tuple[np.ndarray, np.ndarray]:
    ph = ((t - t0 + P / 2.0) % P) - P / 2.0
    m = np.abs(ph) < dur / 2.0
    return m, ph


def vet(t: np.ndarray, flat: np.ndarray, c: dict) -> Tuple[bool, dict]:
    """
    Vet candidate against common astrophysical false-positive indicators:
      - Half-period alias correction
      - Odd/even transit depth discrepancy
      - Secondary eclipse depth & significance
      - Minimum transit count
    """
    sd = 1.4826 * np.median(np.abs(flat - np.median(flat)))
    P, t0, dur = c["P"], c["t0"], c["dur"]
    d = {"P_used": P}

    def sec_depth(p_test: float):
        ps = ((t - t0) % p_test) - p_test / 2.0
        m = np.abs(ps) < dur / 2.0
        if m.sum() < 5:
            return 0.0, 0.0
        dep = 1.0 - flat[m].mean()
        z = dep / (sd / np.sqrt(m.sum()) + 1e-12)
        return dep, z

    prim_m, _ = _stat(t, flat, P, t0, dur)
    prim = 1.0 - flat[prim_m].mean() if prim_m.any() else 0.0

    # Half-period alias check: if full-depth dip at phase 0.5, true period is P/2
    sdep, sz = sec_depth(P)
    if prim > 0 and sz > 3.5 and sdep > 0.7 * prim:
        P = P / 2.0
        d["P_used"] = P
        d["alias_halved"] = True
        prim_m, _ = _stat(t, flat, P, t0, dur)
        sdep, sz = sec_depth(P)

    n = np.round((t - t0) / P).astype(int)
    ph = (t - t0) - n * P
    intr = np.abs(ph) < dur / 2.0
    odd, even = intr & (n % 2 == 1), intr & (n % 2 == 0)
    ok = True

    d["n_transits"] = int(len(np.unique(n[intr])))
    if d["n_transits"] < 2:
        ok = False
        d["fail"] = "n_transits<2"

    if odd.sum() >= 5 and even.sum() >= 5:
        z = abs(flat[odd].mean() - flat[even].mean()) / (sd * np.sqrt(1.0 / odd.sum() + 1.0 / even.sum()) + 1e-12)
        d["odd_even_z"] = float(z)
        if z > 3.5:
            ok = False
            d["fail"] = "odd_even"

    d["secondary_z"] = float(sz)
    if sz > 3.5 and sdep > 0.15 * max(prim, 1e-9):
        ok = False
        d["fail"] = d.get("fail", "secondary")

    return ok, d


# ----------------------------------------------------------------- Gaia Q3C vetting
def vet_gaia(ra: Optional[float] = None, dec: Optional[float] = None,
             source_id: Optional[str] = None,
             aperture_arcsec: float = 42.0) -> dict:
    """
    Cross-match candidate against local PostgreSQL/Q3C Gaia catalog:
      1. Nearby aperture companion crowding (contamination check within 42 arcsec).
      2. Renormalised Unit Weight Error (RUWE > 1.4 flags unresolved binaries).
    """
    res = {
        "aperture_checked": False,
        "companion_count_42arcsec": 0,
        "ruwe": None,
        "ruwe_flagged": False,
        "aperture_contamination_risk": False,
        "notes": []
    }
    if ra is None or dec is None:
        res["notes"].append("No celestial coordinates provided; skipping Gaia Q3C check")
        return res

    try:
        from src.database import postgres_conn
        from sqlalchemy import text

        postgres_conn.connect()
        with postgres_conn.session() as session:
            # 1. Nearby aperture stars within 42 arcsec
            radius_deg = aperture_arcsec / 3600.0
            query_crowd = text("""
                SELECT source_id, phot_g_mean_mag,
                       q3c_dist(ra, dec, :ra, :dec) * 3600.0 AS sep_arcsec
                FROM stars
                WHERE q3c_radial_query(ra, dec, :ra, :dec, :radius_deg)
                ORDER BY sep_arcsec ASC
            """)
            crowd_rows = session.execute(query_crowd, {
                "ra": ra,
                "dec": dec,
                "radius_deg": radius_deg
            }).fetchall()

            res["aperture_checked"] = True
            # Exclude the target itself if within 1.0 arcsec
            companions = [r for r in crowd_rows if (r[2] or 0.0) > 1.0]
            res["companion_count_42arcsec"] = len(companions)
            if len(companions) > 0:
                res["aperture_contamination_risk"] = True
                res["notes"].append(f"Found {len(companions)} nearby stars in {aperture_arcsec}\" TESS aperture")

            # 2. Target RUWE
            if source_id:
                query_ruwe = text("SELECT ruwe FROM stars WHERE source_id = :sid LIMIT 1")
                ruwe_val = session.execute(query_ruwe, {"sid": str(source_id)}).scalar()
            else:
                # Closest star within 2.0 arcsec
                query_ruwe = text("""
                    SELECT ruwe FROM stars
                    WHERE q3c_radial_query(ra, dec, :ra, :dec, 2.0/3600.0)
                    ORDER BY q3c_dist(ra, dec, :ra, :dec) ASC LIMIT 1
                """)
                ruwe_val = session.execute(query_ruwe, {"ra": ra, "dec": dec}).scalar()

            if ruwe_val is not None:
                res["ruwe"] = float(ruwe_val)
                if res["ruwe"] > 1.4:
                    res["ruwe_flagged"] = True
                    res["notes"].append(f"RUWE={res['ruwe']:.2f} > 1.4 (astrometric binary or blended excess noise)")
            else:
                res["notes"].append("Target not found in local Gaia slice")
        postgres_conn.close()
    except Exception as exc:
        res["notes"].append(f"PostgreSQL/Q3C lookup bypassed: {exc}")

    return res


# ----------------------------------------------------------------- statistics
def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1.0 + z * z / n
    c = (p + z * z / (2.0 * n)) / den
    h = z * np.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / den
    return float(max(0.0, c - h)), float(min(1.0, c + h))


def rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return dict(k=int(k), n=int(n), rate=round(k / n, 4) if n else None, ci95=[round(lo, 4), round(hi, 4)])


# ----------------------------------------------------------------- leak guard + commit
class DataVault:
    """
    Holds time-series sectors. The held-out sector is strictly unreadable until a prediction
    ephemeris is hash-committed.

    Observation time bounds (t_start, t_stop) are public mission scheduling metadata
    and accessible via `vault.bounds(i)` without disclosing held-out flux.
    """

    def __init__(self, sectors: List[Any], holdout: int = 2):
        self._s = sectors
        self._h = holdout
        self.commit_hash: Optional[str] = None
        bounds = []
        for s in sectors:
            if s is not None and isinstance(s, (list, tuple)) and len(s) > 0:
                t_arr = s[0]
                if isinstance(t_arr, np.ndarray) and len(t_arr) > 0:
                    bounds.append((float(t_arr[0]), float(t_arr[-1])))
                elif isinstance(t_arr, (list, tuple)) and len(t_arr) > 0 and isinstance(t_arr[0], (int, float, np.number)):
                    bounds.append((float(t_arr[0]), float(t_arr[-1])))
                else:
                    bounds.append((0.0, 0.0))
            else:
                bounds.append((0.0, 0.0))
        self._bounds = bounds

    def bounds(self, i: int) -> Tuple[float, float]:
        """Public observation window boundaries for sector i."""
        return self._bounds[i]

    def get(self, i: int) -> Tuple[np.ndarray, np.ndarray]:
        """Access sector (time, flux). Sector `holdout` is blocked before commit."""
        if i == self._h and self.commit_hash is None:
            raise PermissionError("held-out sector requested before prediction commit")
        return self._s[i]

    def commit(self, record: dict) -> str:
        blob = json.dumps(record, sort_keys=True).encode()
        self.commit_hash = hashlib.sha256(blob).hexdigest()
        return self.commit_hash


def refine_joint(ts: List[np.ndarray], flats: List[np.ndarray], c: dict) -> dict:
    """Fine period search around single-sector detection using sectors 0 and 1 jointly."""
    t = np.concatenate(ts)
    f = np.concatenate(flats)
    P0, dur = c["P"], c["dur"]
    base = max(t) - min(t)
    step = dur / 10.0 * P0 / max(base, 1.0)
    periods = np.arange(P0 * 0.985, P0 * 1.015, max(step, 1e-5))
    r = BoxLeastSquares(t, f).power(periods, [dur], objective="snr")
    k = int(np.argmax(r.power))
    return dict(P=float(r.period[k]), t0=float(r.transit_time[k]), dur=dur)


def score_prediction(rng: np.random.Generator, t: np.ndarray, flat: np.ndarray,
                     e: dict, min_windows: int = 8) -> Tuple[float, Optional[float], int]:
    """
    Score prediction against independent, non-overlapping phase windows in the held-out sector.
    Returns (in-transit depth stat, p_value, number of independent null windows).
    """
    from scipy.stats import t as student_t
    P, t0, dur = e["P"], e["t0"], e["dur"]

    def stat(off: float) -> float:
        ph = ((t - (t0 + off) + P / 2.0) % P) - P / 2.0
        m = np.abs(ph) < dur / 2.0
        return 1.0 - flat[m].mean() if m.sum() > 3 else np.nan

    s = stat(0.0)
    off0 = rng.uniform(0, dur)
    offs = np.arange(off0 + dur, P - dur / 2.0, dur)
    offs = offs[(offs >= 1.0 * dur) & (offs <= P - 1.0 * dur)]
    null = np.array([stat(o) for o in offs])
    null = null[np.isfinite(null)]

    if len(null) < min_windows or not np.isfinite(s):
        return float(s) if np.isfinite(s) else 0.0, None, int(len(null))

    z = (s - null.mean()) / (null.std(ddof=1) * np.sqrt(1.0 + 1.0 / len(null)) + 1e-12)
    return float(s), float(student_t.sf(z, len(null) - 1)), int(len(null))


def blind_predict(rng: np.random.Generator, sectors: List[Tuple[np.ndarray, np.ndarray]],
                  thr: float, truth: Optional[dict] = None, alpha: float = 0.01,
                  force: bool = False, code_hash: str = "") -> dict:
    vault = DataVault(sectors, holdout=2)
    t0_, f0 = vault.get(0)
    t1_, f1 = vault.get(1)
    c0, flat0 = detect(t0_, f0)

    if c0["sde"] < thr and not force:
        return dict(status="no_detection")

    flat1 = detrend(t1_, f1)
    e = refine_joint([t0_, t1_], [flat0, flat1], c0)

    # Calculate predicted mid-transit times in held-out sector using public window bounds
    lo, hi = vault.bounds(2)
    k0 = int(np.ceil((lo - e["t0"]) / e["P"]))
    k1 = int(np.floor((hi - e["t0"]) / e["P"]))
    pred_times = [round(e["t0"] + k * e["P"], 5) for k in range(k0, k1 + 1)]
    rec = dict(ephemeris=e, predicted_times=pred_times, code=code_hash)

    # Leak guard verification
    try:
        vault.get(2)
        leaked = True
    except PermissionError:
        leaked = False

    h = vault.commit(rec)
    t2, f2 = vault.get(2)
    s, p, nw = score_prediction(rng, t2, detrend(t2, f2), e)

    if p is None:
        return dict(status="untestable", n_windows=nw, commit=h[:12], leak_before_commit=leaked)

    out = dict(status="scored", p_value=p, n_windows=nw, stat_ppm=round(s * 1e6, 1), commit=h[:12],
               hit=bool(p < alpha), leak_before_commit=leaked)
    if truth:
        k = np.round((np.mean([lo, hi]) - truth["t0"]) / truth["P"])
        err = (e["t0"] + np.round((np.mean([lo, hi]) - e["t0"]) / e["P"]) * e["P"]) - (truth["t0"] + k * truth["P"])
        out["timing_err_min"] = round(abs(float(err)) * 1440.0, 1)
    return out


# ----------------------------------------------------------------- data sources
class BaseSource:
    """Interface for generating or fetching 3-sector datasets."""
    def get_sectors(self) -> List[Tuple[np.ndarray, np.ndarray]]:
        raise NotImplementedError

    def make_null_sector(self, rng: np.random.Generator, sector_idx: int = 0) -> Tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError

    def inject_planet(self, sector_idx: int, pl: dict) -> Tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError


class SyntheticSource(BaseSource):
    def __init__(self, rng: np.random.Generator, noise_ppm: float = 600.0):
        self.rng = rng
        self.noise_ppm = noise_ppm

    def get_sectors(self) -> List[Tuple[np.ndarray, np.ndarray]]:
        return [synth_sector(self.rng, s, noise_ppm=self.noise_ppm) for s in SYNTH_SECTOR_STARTS]

    def make_null_sector(self, rng: np.random.Generator, sector_idx: int = 0) -> Tuple[np.ndarray, np.ndarray]:
        t, f = synth_sector(rng, SYNTH_SECTOR_STARTS[sector_idx], noise_ppm=self.noise_ppm)
        return t, block_shuffle(rng, f)

    def inject_planet(self, sector_idx: int, pl: dict) -> Tuple[np.ndarray, np.ndarray]:
        return synth_sector(self.rng, SYNTH_SECTOR_STARTS[sector_idx], noise_ppm=self.noise_ppm, signals=[pl])


class RealTessSource(BaseSource):
    """Loads public TESS light curves cached on disk from MAST."""
    def __init__(self, tic_id: str, sectors: Optional[List[int]] = None, force_download: bool = False):
        from src.services.tess_cache import default_tess_cache
        self.tic_id = tic_id
        self.requested_sectors = sectors
        self.cache = default_tess_cache
        self._raw_sectors = self.cache.get_sectors(
            tic_id,
            sectors=sectors,
            max_sectors=3,
            force_download=force_download
        )
        if len(self._raw_sectors) < 3:
            raise ValueError(f"Target TIC {tic_id} has fewer than 3 available sectors (got {len(self._raw_sectors)})")

    def get_sectors(self) -> List[Tuple[np.ndarray, np.ndarray]]:
        return [(t.copy(), f.copy()) for t, f in self._raw_sectors]

    def make_null_sector(self, rng: np.random.Generator, sector_idx: int = 0) -> Tuple[np.ndarray, np.ndarray]:
        t, f = self._raw_sectors[sector_idx]
        return t.copy(), block_shuffle(rng, f)

    def inject_planet(self, sector_idx: int, pl: dict) -> Tuple[np.ndarray, np.ndarray]:
        t, f = self._raw_sectors[sector_idx]
        f_inj = f.copy() - trapezoid(t, **pl)
        return t.copy(), f_inj


# ----------------------------------------------------------------- benchmark runner
def run(args: argparse.Namespace) -> dict:
    rng = np.random.default_rng(args.seed)
    t_start = time.time()
    code_hash = hashlib.sha256(open(__file__, "rb").read()).hexdigest()[:16]

    R: Dict[str, Any] = {
        "config": vars(args),
        "code_hash": code_hash,
        "data_mode": f"real_TESS(TIC {args.tic})" if args.tic else "synthetic"
    }

    # Initialize data source
    if args.tic:
        source: BaseSource = RealTessSource(
            tic_id=args.tic,
            sectors=[int(s) for s in args.sectors] if args.sectors else None,
            force_download=args.force_download
        )
        t_sample, f_sample = source.get_sectors()[0]
        R["target_info"] = {
            "tic_id": args.tic,
            "cadence_min": round(float(np.median(np.diff(t_sample))) * 1440.0, 2),
            "points_per_sector": len(t_sample),
            "rms_ppm": round(float(np.std(f_sample) * 1e6), 1)
        }
    else:
        source = SyntheticSource(rng, noise_ppm=600.0)
        R["target_info"] = {"type": "synthetic_standard", "noise_ppm": 600.0}

    # 1. Null calibration (A) and independent evaluation (B)
    print("Stage 1/5: Running null calibration...")
    def null_sde(n: int) -> np.ndarray:
        out = []
        for _ in range(n):
            t, f_null = source.make_null_sector(rng, sector_idx=0)
            out.append(detect(t, f_null)[0]["sde"])
        return np.array(out)

    A = null_sde(args.n_null)
    thr = float(np.quantile(A, 0.99))
    B = null_sde(args.n_null)
    R["null"] = dict(
        threshold_sde=round(thr, 2),
        false_alarm_on_independent_set=rate(int((B >= thr).sum()), len(B)),
        note="threshold set on set A (1% quantile), FAP measured on independent set B"
    )

    # 2. Injection-recovery grid
    print("Stage 2/5: Running injection-recovery grid...")
    periods = [1.5, 3.0, 6.0, 10.0]
    depths = [300, 600, 1200, 2500] if not args.quick else [600, 1500]
    grid = {}
    kept = tot = 0
    for P in periods:
        for dep in depths:
            rec = alias = det = 0
            for _ in range(args.n_trials):
                pl = planet(rng, P, dep)
                t, f = source.inject_planet(sector_idx=0, pl=pl)
                c, flat = detect(t, f)
                if c["sde"] >= thr:
                    det += 1
                    if abs(c["P"] / P - 1.0) < 0.02:
                        rec += 1
                    elif min(abs(c["P"] / P - 0.5), abs(c["P"] / P - 2.0)) < 0.02:
                        alias += 1
                    if abs(c["P"] / P - 1.0) < 0.02 or alias:
                        tot += 1
                        kept += int(vet(t, flat, c)[0])
            grid[f"P={P}d,depth={dep}ppm"] = dict(
                recovered=rate(rec, args.n_trials),
                alias_detections=alias
            )
    R["injection_recovery"] = grid
    R["planet_retention_after_vetting"] = rate(kept, tot)

    # 3. False positives: EBs and nulls through full ladder
    print("Stage 3/5: Running false-positive vetting ladder...")
    def ladder(t: np.ndarray, f: np.ndarray) -> Claim:
        c, flat = detect(t, f)
        if c["sde"] < thr:
            return Claim.NOISE
        ok, _ = vet(t, flat, c)
        return Claim.CANDIDATE if ok else Claim.SIGNAL

    n_eb = args.n_trials * 5
    eb_sig = eb_cand = 0
    for _ in range(n_eb):
        eb_signals = eclipsing_binary(rng, rng.uniform(1.5, 8.0), rng.uniform(1500, 5000))
        t_base, f_base = source.get_sectors()[0]
        f_eb = f_base.copy()
        for s in eb_signals:
            f_eb -= trapezoid(t_base, **s)
        lv = ladder(t_base, f_eb)
        eb_sig += int(lv >= Claim.SIGNAL)
        eb_cand += int(lv >= Claim.CANDIDATE)

    nl_cand = 0
    for _ in range(args.n_null):
        t_null, f_null = source.make_null_sector(rng, sector_idx=0)
        nl_cand += int(ladder(t_null, f_null) >= Claim.CANDIDATE)

    R["false_positives"] = dict(
        eb_detected_as_signal=rate(eb_sig, n_eb),
        eb_reaching_candidate=rate(eb_cand, n_eb),
        null_reaching_candidate=rate(nl_cand, args.n_null)
    )

    # 4. Blind prediction across held-out sector
    print("Stage 4/5: Running blind prediction on held-out sector 2...")
    hits = scored = untest = 0
    errs = []
    ps_null = []
    untest_null = 0

    base_sectors = source.get_sectors()

    for _ in range(args.n_blind):
        P = rng.uniform(2.5, 8.0)
        pl = planet(rng, P, 1500)
        sec_inj = []
        for t_s, f_s in base_sectors:
            sec_inj.append((t_s.copy(), f_s.copy() - trapezoid(t_s, **pl)))
        o = blind_predict(rng, sec_inj, thr, truth=pl, code_hash=code_hash)
        if o["status"] == "scored":
            scored += 1
            hits += int(o["hit"])
            errs.append(o.get("timing_err_min", np.nan))
        elif o["status"] == "untestable":
            untest += 1

    for _ in range(args.n_blind * 3):
        null_sectors = [
            (t_s.copy(), block_shuffle(rng, f_s))
            for t_s, f_s in base_sectors
        ]
        o = blind_predict(rng, null_sectors, thr, force=True, code_hash=code_hash)
        if o["status"] == "scored":
            ps_null.append(o["p_value"])
        else:
            untest_null += 1

    ps_arr = np.array(ps_null)
    R["blind_prediction"] = dict(
        planets_total=args.n_blind,
        planets_scored=scored,
        planets_untestable=untest,
        planets_not_detected=args.n_blind - scored - untest,
        hit_rate_among_scored=rate(hits, scored),
        median_timing_err_min=float(np.nanmedian(errs)) if errs else None,
        null_forced_predictions=dict(
            n_scored=len(ps_arr),
            n_untestable=untest_null,
            frac_p_below_0p01=rate(int((ps_arr < 0.01).sum()), len(ps_arr)),
            frac_p_below_0p05=rate(int((ps_arr < 0.05).sum()), len(ps_arr)),
            note="calibrated if ~1% and ~5%"
        )
    )

    # 5. Leak guard self-test
    print("Stage 5/5: Verifying leak guard & Gaia Q3C cross-match...")
    v = DataVault([None, None, ("time_secret", "flux_secret")], holdout=2)
    try:
        v.get(2)
        guard = False
    except PermissionError:
        guard = True
    v.commit({"ephemeris": "committed"})
    R["leak_guard"] = dict(
        blocked_before_commit=guard,
        released_after_commit=(v.get(2) == ("time_secret", "flux_secret"))
    )

    # Gaia Q3C catalog check (if coordinates provided or available for TIC)
    ra_val = getattr(args, "ra", None)
    dec_val = getattr(args, "dec", None)
    if args.tic == "261136679" and ra_val is None:
        ra_val, dec_val = 84.2911, -80.4691     # Pi Mensae coordinates
    R["gaia_q3c_vetting"] = vet_gaia(ra=ra_val, dec=dec_val)

    R["runtime_s"] = round(time.time() - t_start, 1)
    return R


def main():
    ap = argparse.ArgumentParser(description="TaarYa Time-Domain Evaluation Harness")
    ap.add_argument("--seed", type=int, default=7, help="Random seed")
    ap.add_argument("--tic", type=str, default=None, help="TESS Input Catalog ID (e.g. 261136679)")
    ap.add_argument("--sectors", nargs="+", type=int, default=None, help="TESS sector numbers")
    ap.add_argument("--ra", type=float, default=None, help="Target RA in degrees")
    ap.add_argument("--dec", type=float, default=None, help="Target Dec in degrees")
    ap.add_argument("--force-download", action="store_true", help="Force re-download from MAST")
    ap.add_argument("--n-null", type=int, default=100, help="Null trials for threshold calibration")
    ap.add_argument("--n-trials", type=int, default=10, help="Injection trials per cell")
    ap.add_argument("--n-blind", type=int, default=20, help="Blind prediction trials")
    ap.add_argument("--quick", action="store_true", help="Quick verification run with reduced trials")
    ap.add_argument("--out", default="td_harness_results.json", help="Output path for results JSON")

    args = ap.parse_args()
    if args.quick:
        args.n_null = min(args.n_null, 25)
        args.n_trials = min(args.n_trials, 4)
        args.n_blind = min(args.n_blind, 6)

    results = run(args)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    summary_keys = ["data_mode", "null", "planet_retention_after_vetting", "false_positives",
                    "blind_prediction", "leak_guard", "gaia_q3c_vetting", "runtime_s"]
    print("\n--- Harness Evaluation Summary ---")
    print(json.dumps({k: results[k] for k in summary_keys if k in results}, indent=2))


if __name__ == "__main__":
    main()
