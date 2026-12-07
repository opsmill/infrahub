# Alignment check

**Source**: [design doc](https://app.notion.com/p/3ef228b830258130b788d4e2d9c2d357), stage 1 rows and decisions D1–D9, read on 2026-12-03; the coordinator's scope for this repository.

**Verdict**: ⚠️ MINOR DRIFT (proceeding)

| Severity | Category | Source | Spec | Description |
|---|---|---|---|---|
| Minor | added | D8 lists four stage 1 states | FR-001 | The state `unknown` reports a license service that failed (D2: a defect never stops Infrahub). No banner. |
| Minor | changed | D7: two questions | FR-004 | "May this process start" is split in a check without side effects and a startup step, so `infrahub upgrade` never writes the evaluation start (D3, D5). |
| Minor | changed | D5, D7: the replacing edition records and counts the evaluation | plan § Design | The 30-day arithmetic and the Root record were Community helpers; on 2026-12-07 they moved to the replacing edition, as D5 and D7 place them. |
| Minor | dropped | D2: the startup error links the license agreement | FR-007 | Which agreement the link opens is open (Q2); the error names the variable and has no link yet. |

**Action**: proceed to implementation; the four points are recorded in plan.md and will be stated in `dev/knowledge/backend/licensing.md`.
