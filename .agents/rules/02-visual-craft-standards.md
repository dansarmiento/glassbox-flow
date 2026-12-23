---
trigger: model_decision
description: Visual design tokens, obsidian dark theme, typography, SVG packet motion, and dual-lens UX standards for glassbox-flow UI surfaces.
---

# 02 — Visual Craft Standards

## Obsidian Dark Palette
| Role | Hex Token | Usage |
| :--- | :--- | :--- |
| Canvas Background | `#090D14` | Primary viewport and topology canvas background |
| Primary Surface | `#111827` | Cards, panels, inspector drawers |
| Elevated Surface | `#1A2234` | Hover cards, selected artifact headers, KPI chips |
| Hairline Border | `#243047` | Panel dividers, table gridlines, node strokes |
| Cyan Accent | `#22D3EE` | Active edge traversal, selected node halo, primary data trace |
| Emerald Pass | `#10B981` | Passed DQD/AST/parity/OBO guardrails, verified citations |
| Amber HITL / Warn | `#F59E0B` | `ESCALATE_HUMAN`, `autonomous_denial_blocked=true`, contradictions |
| Red Fail / Block | `#EF4444` | Blocked guardrails, schema violations, fail-closed denials |

## Typography & Numeric Precision
- UI copy & labels: **`Inter`** (sans-serif).
- Code gates, Spark EXPLAIN plans, SHA-256 checksums, JSON patches, char offsets, and telemetry IDs: **`JetBrains Mono`** (monospace).
- Always apply `font-variant-numeric: tabular-nums` to KPI metrics, row counts, latency readings, parity deltas (`0.00`), and timestamps.

## Topology Motion & Dual-Lens Clarity
- Animate `glassbox.edge.traversed` packets along SVG paths using declarative SVG `<animateMotion>` elements synced to step progression and cyclic iteration badges (`iter 1`, `iter 2`).
- Every artifact inspection drawer supports a Business / Developer dual lens (`business_caption` vs `dev_notes`, raw AST/JSON/SQL/EXPLAIN views) without exposing raw tokens or host paths.
- Keep `display_meta` strictly bounded (`<= 12` keys, `<= 120` chars/string) so UI chips never overflow or pollute layout grids.
