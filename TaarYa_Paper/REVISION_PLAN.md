# TaarYa Manuscript Revision Plan

Updated 2026-10-28 after the decision and reviews for ASCOM-D-26-00274.

## Recommendation

Do not resubmit the current claims unchanged. The decision was a rejection, not an invitation to revise, so prepare a materially improved research-software paper for a suitable venue after the evidence gaps below are addressed. Keep the present manuscript as an honest prototype paper in the meantime. A larger system by itself will not answer the reviewers: the next work must make the data and evaluation reproducible and show whether the added components help an astronomy user.

## Changes made in this draft

- Reframed the contribution as workflow and software integration; removed claims of significant or general retrieval improvement.
- Replaced the "representative" corpus language with a purposive-sample description and stated the missing source-ID and query manifests.
- Documented title-plus-abstract embedding from the ingestion implementation and identified the missing arXiv snapshot manifest.
- Recast benchmark pass rates as project-defined software checks, not independent relevance judgements.
- Marked semantic-only star-ranking metrics as not applicable because that configuration returns papers.
- Reported the three region-level ablation behavior and the archived, broad bootstrap intervals; clarified that they do not support inference.
- Explained that graph expansion does not improve P@10 under the current labels and has higher archived latency.
- Removed the schematic HR figure and unmeasured scalability latency projections.
- Added a deterministic seed and identifier order to the offline ablation fixture, and added an evaluation-mode field to new ablation output. Historical results still need a fresh, manifested rerun.

## Work needed before stronger claims

1. Publish immutable data manifests: Gaia source IDs, region centres and radii, TAP/ADQL queries, retrieval dates, row provenance, synthetic-record flags, and checksums. Publish arXiv IDs, query terms, date/sort rules, and deduplication rules for the paper corpus.
2. Run the complete suite from a clean deployment and archive a machine-readable manifest with commit, dependency and backend versions, hardware, resource limits, run mode, dataset checksums, configuration, and raw per-query outputs. Report warm-up and repeated-run latency distributions.
3. Expand the ablation to more predeclared, data-populated regions. Treat region as the unit of generalisation, report per-region outcomes and uncertainty, and keep relevance labels independent of the ranking outputs.
4. Obtain independent relevance labels for a fixed candidate pool from astronomy researchers, with an adjudication procedure. Validate discovery ranking separately against external catalogues or published target lists; do not use synthetic injections to estimate scientific precision.
5. Compare paired tasks against a practical baseline using TOPCAT cone search plus manual filtering and, where appropriate, a VO/PyVO workflow. Measure both shortlist quality and time-to-completion; do not rely on component latency alone.
6. Evaluate graph contribution as a separate ablation. Track edge provenance and confidence, test alternative expansion weights, and retain graph ranking only if it helps on independent labels without unacceptable latency.
7. Report hardware and resource needs from measured deployments. Avoid projecting billion-row query latency from asymptotic complexity; benchmark representative data sizes directly.

## Scope of the current draft

The manuscript edits describe limitations and archived evidence. They do not claim that the new deterministic fallback has been rerun, that any external validation has occurred, or that the system is ready for scientific candidate selection. No email response or journal resubmission has been sent.
