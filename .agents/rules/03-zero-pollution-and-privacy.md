---
trigger: always_on
description: Zero-PHI, synthetic provenance, secret redaction, host path hygiene, and fail-closed privacy rules.
---

# 03 — Zero Pollution & Privacy

## Synthetic Data & Zero PHI
- Every fixture, demo dataset, and test trace MUST declare synthetic provenance via C3 `SourceManifestArtifact.zero_phi_attestation`.
- Never place real patient data, real clinical notes, or unredacted PHI anywhere in code, fixtures, logs, or screenshots.
- Honor small-cell privacy suppression using the exact marker `"<10 (Suppressed)"` in `TableDeltaArtifact.suppressed_cells`.

## Secret & Host-Path Hygiene
- NEVER commit or emit:
  - Absolute macOS home directory paths (`<macOS-home>/<username>/` or bare `<macOS-home>/<username>`).
  - Databricks PATs (`dapi...`), `Bearer` tokens, JWTs (`eyJ...`), or basic-auth URL credentials (`user:pass@`).
- `AccessContext` records ONLY boolean `has_token_present` and `fail_closed_enforced` plus non-secret labels/scopes — never raw token values.
- `TraceBundleReceipt` must verify `within_2mb_budget` (`<= 2_097_152` bytes), `is_synthetic_verified`, `zero_secret_violations`, and `zero_host_path_leaks`.
- Sample row snapshots in C3 and C6 are hard-capped at `<= 25` rows to prevent data bloat or bulk leakage.
