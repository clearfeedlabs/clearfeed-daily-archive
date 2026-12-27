# Daily Snapshot Archive — storage sizing

Measured from the live Day 1 archive for Dec 27, 2026. All sizes below use decimal MB (1 MB = 1,000,000 bytes).

## Free-tier options

| Storage | Free capacity | Other limits | Assessment |
|---|---|---|---|
| GitHub public repository | Recommended under 1 GB; strongly recommended under 5 GB | Warns above 50 MiB per file; blocks files above 100 MiB. Standard GitHub Actions runners are free for public repositories. | Suitable. Keep mutable state out of Git history or account for every committed version. |
| Cloudflare R2 | 10 GB-month | 1 million Class A operations and 10 million Class B operations per month; no egress charges. | Most room for growth. Enabling R2 may require billing setup; do not enable it without approval. |
| Cloudflare KV | 1 GB | 1,000 writes/day and 100,000 reads/day on the free plan; 25 MiB per value. | Suitable for small daily files, but shares the account's free allowance with the existing waitlist. |

Sources:
- https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits
- https://docs.github.com/en/billing/concepts/product-billing/github-actions
- https://developers.cloudflare.com/r2/pricing/
- https://developers.cloudflare.com/kv/platform/limits/

## Day 1 measured data

| Source | Records | Compressed bytes |
|---|---:|---:|
| ATS job postings (32 boards) | 6,992 | 665,254 |
| SEC Form D | 285 | 32,500 |
| CO/CT/NY formations | 6,617 | 543,558 |
| Weather references | 192 | 18,106 |
| **Total** | **14,086** | **1,259,418** |

## 90-day projection

Only one day has been collected, so future change rates are assumptions. The estimates below compress samples of Day 1 records.

- ATS: 5% of postings added, changed, or removed per day in the base case; 3% low and 20% high.
- Form D: one new filing day's worth each day, conservatively including weekends.
- Formations: one seventh of the initial seven-day window each day.
- Weather: 50% of Day 1 weather records per day in the base case.

| Scenario | Estimated daily diff | 90-day compressed data |
|---|---:|---:|
| Low change | 0.143 MB | 13.98 MB |
| Base change | 0.161 MB | 15.59 MB |
| High change | 0.273 MB | 25.53 MB |
| Full copy every day, no growth | 1.259 MB | 113.35 MB |
| 2,000 ATS boards, base change | 2.505 MB | 265.10 MB |
| 2,000 ATS boards, high change | 8.970 MB | 840.52 MB |

The 2,000-board estimate scales the current ATS data linearly. The current seed list includes many large employers, so this is likely conservative.

## Logs and local state

Day 1 request_log.json is about 194 KB because it records every HTTP request in readable JSON. If retained uncompressed for 90 days, request logs add roughly 17.5 MB; compressing those logs reduces them substantially. The current-state index is about 1.23 MB and is overwritten locally each day. Do not commit a new copy of that full state every day: 90 copies would add roughly 110 MB to Git history at current scale. The state can be rebuilt with collectors/restore_state.py.

## Recommendation

Use a public GitHub repository only after Shaun approves creating and pushing it, and keep the existing diff-only design. At current scale, the 90-day base projection is about 1.6% of GitHub's recommended 1 GB and 0.16% of R2's 10 GB. At 2,000 boards, monitor weekly and reassess if the projected size approaches 800 MB. No paid storage is needed for this projection.

## Limitations

These are projections from a single day, not measured multi-day growth. Adding boards, retaining extra logs, or committing mutable state increases storage. Not all companies file Form D. A job posting open longer is not proof of hiring difficulty; disappearance of a posting does not prove a hire; labeled as posting duration.
