# TESS Screening Workflow

`POST /api/tess/analyze` accepts a numeric TIC identifier and an optional list
of sector numbers. It queries public MAST observation metadata, requests only
SPOC science light-curve products, and streams a bounded number of FITS files
without persisting them. The MAST observation/product split and LC product
filter follow the [MAST TESS archive guidance](https://outerspace.stsci.edu/spaces/TESS/pages/30278757/7.0%2B-%2BTips%2Band%2BTricks%2Bto%2BGetting%2BTESS%2BData%2BAt%2BMAST).

## Screening Method

- Use `PDCSAP_FLUX` when available, otherwise `SAP_FLUX`; normalize each file
  by its own median before stitching sectors.
- Retain only finite timestamps, positive finite flux, and `QUALITY == 0` rows.
- Remove duplicate timestamps and sort chronologically.
- When over 20,000 points, reduce contiguous index bins by median for the BLS
  computation; preserve the pre-reduction point count in the response.
- Search periods from 0.5 days to `min(20 days, baseline / 3)` using Astropy
  Box Least Squares, five fixed duration values, an 8,000-period grid maximum,
  and the recorded periodogram settings.

## Limits and Provenance

- TIC identifiers contain 1-12 digits; sectors are distinct integers from 1 to
  999, with at most five requested.
- At most five public products are considered, each at most 32 MiB, with a
  64 MiB aggregate download cap.
- Each FITS product is capped at 100,000 rows; analysis is capped at 20,000
  samples and the preview at 1,200 points.
- The endpoint allows four requests per rate bucket per ten minutes and two
  concurrent analyses per process. A keyed hash maps remote addresses to 8,192
  fixed buckets; collisions conservatively share a quota. This bounds memory but
  can throttle colliding clients, so it is a local safeguard, not distributed
  quota enforcement. Multi-worker deployments must add a shared gateway limit.
- The response records MAST product URI, SPOC provenance, sector, selected flux
  column, quality rule, relevant FITS headers, and downloaded-file SHA-256.

## Interpretation

The strongest BLS peak is returned as an `unvalidated_candidate_signal`; there
is no significance threshold or false-positive model in this screening step.
It does not confirm a planet, identify the transited star, or reject eclipsing
binaries, blends, stellar variability, or instrumental effects. MAST notes that
PDCSAP cotrending may remove astrophysical signals, so inspect SAP or pixel-level
data when interpreting a candidate ([MAST processing levels](https://outerspace.stsci.edu/spaces/TESS/pages/16712852/2.1%2BLevels%2Bof%2Bdata%2Bprocessing)).

No live MAST query is part of the test suite. Unit tests build FITS fixtures in
memory and use a fake archive adapter; deployment verification against a known
public target remains necessary before scientific use.
