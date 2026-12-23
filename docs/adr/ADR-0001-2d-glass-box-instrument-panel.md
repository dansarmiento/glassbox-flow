# ADR-0001 — 2D Glass-Box Instrument Panel Over 3D/WebGL Factories

- **Status:** Accepted
- **Milestone:** M0
- **Date:** 2026-12-23
- **Scope:** Frontend architecture and visual craft standards (`frontend/`, introduced in M2)

## Context

`glassbox-flow` provides live and offline replayable observability across regulated healthcare prior-authorization reviews, agentic orchestration loops, and lakehouse PySpark-to-SQL/Delta migrations. Its target users span two distinct audiences:

1. **Executive and Clinical / Business Reviewers**, who need immediate evidence of provenance, policy compliance, human-in-the-loop (HITL) escalation, and financial or row-count parity without decoding raw logs.
2. **Platform and Data Engineers**, who need exact SQL/Python AST checks, Spark `EXPLAIN FORMATTED` operator highlights, RFC 6902 state patches, character-offset citations, SHA-256 parity digests, and correlation pointers to external telemetry backends.

A common demo pattern for agentic systems is a 3D or WebGL "virtual factory" scene with isometric floors, moving avatars, and floating holographic cards. In enterprise and healthcare evaluations, that visual metaphor introduces severe drawbacks:

- **Low information density and legibility loss:** Perspective projection blurs small monospace text, truncates tabular diffs, and degrades sharply under Zoom and Microsoft Teams video compression.
- **Buyer skepticism:** Regulated enterprise and clinical stakeholders expect clinical-grade audit instruments rather than gamified spatial dioramas.
- **Slow dual-lens inspection:** Navigating a 3D camera slows transitions between high-level business summaries and byte-accurate engineering artifacts.
- **Client overhead and test fragility:** WebGL contexts consume laptop GPU/battery budgets, complicate keyboard navigation and accessibility, and weaken deterministic screenshot verification in headless CI.

## Decision

`glassbox-flow` commits to a **strictly 2D glass-box instrument panel** built with standard DOM/HTML/CSS layout primitives and declarative SVG graph rendering.

- **Graph Rail Stack:** Locked `@xyflow/react` paired with `elkjs` deterministic DAG layout.
- **Edge Motion:** Declarative SVG `<animateMotion>` pulse packets synced to `glassbox.edge.traversed` step progression and cyclic iteration badges (`iter 1`, `iter 2`).
- **Explicit Exclusion:** Zero WebGL, zero Three.js, zero 3D canvas shaders, and zero isometric "factory" metaphors anywhere in the product surface.

## Visual Design & Layout Guarantees

All UI surfaces introduced from M2 onward must honor the canonical standards in `.agents/rules/02-visual-craft-standards.md`:

### 1. 25/75 Data-First Viewport Allocation
- **~25% Left / Topology Navigation Rail:** Compact, locked `@xyflow/react` + `elkjs` pipeline graph displaying declared Stage 0 origin through downstream transform, agent, guardrail, HITL, and serving nodes. Default presentation mode locks pan/zoom chaos so reviewers retain instant spatial orientation across replay steps and cyclic iterations.
- **~75% Primary Artifact & Inspection Surface:** High-density workspace presenting tabular deltas, character-offset document provenance, code/EXPLAIN gates, HITL disposition controls, KPI strips, and dual Business / Developer lens drawers switching cleanly between `business_caption` and `dev_notes` (plus raw AST/SQL/JSON views without exposing tokens or host paths).

### 2. Obsidian Clinical-Precision Dark Palette

| Role | Hex Token | Usage |
| :--- | :--- | :--- |
| Canvas Background | `#090D14` | Primary viewport and topology canvas background |
| Primary Surface | `#111827` | Cards, panels, and inspector drawers |
| Elevated Surface | `#1A2234` | Hover cards, selected artifact headers, and KPI chips |
| Hairline Border | `#243047` | Panel dividers, table gridlines, and node strokes |
| Cyan Accent | `#22D3EE` | Active edge traversal, selected node halo, and primary data trace |
| Emerald Pass | `#10B981` | Passed DQD/AST/parity/OBO guardrails and verified citations |
| Amber HITL / Warn | `#F59E0B` | `ESCALATE_HUMAN`, `autonomous_denial_blocked=true`, and contradictions |
| Crimson Fail / Block | `#EF4444` | Blocked guardrails, schema violations, and fail-closed denials |

### 3. Typography & Numeric Precision
- **UI Copy & Labels:** `Inter` (sans-serif) for navigation, section headers, and executive captions.
- **Technical Payloads:** `JetBrains Mono` (monospace) for code gates, Spark `EXPLAIN FORMATTED` plans, SHA-256 checksums, RFC 6902 JSON patches, character offsets, and telemetry identifiers.
- **Numeric Alignment:** `font-variant-numeric: tabular-nums` enforced on all KPI metrics, row counts, latency readings, parity deltas (such as `0.00`), and timestamps so columns align vertically during step scrubbing.

### 4. Bounded Metadata & Edge Motion Discipline
- Declarative SVG `<animateMotion>` packet pulses follow deterministic SVG paths emitted by the `@xyflow/react` + `elkjs` rail without introducing WebGL or imperative animation loops.
- Artifact metadata chips draw exclusively from bounded `display_meta` (`<= 12` keys, `<= 120` characters per string value), preventing dynamic payload drift from overflowing cards or breaking grid symmetry.

## Consequences & Trade-Offs

### Positive
- **Enterprise and Healthcare Credibility:** High-contrast hairline geometry, neutral obsidian surfaces, and restrained semantic accents match clinical audit and platform-engineering expectations.
- **Video-Compression Legibility:** Flat 2D typography, crisp `#243047` dividers, and `JetBrains Mono` tabular formatting survive low-bitrate Zoom and Teams screen sharing without perspective aliasing.
- **Dual Customer / Developer Lens Speed:** Reviewers switch between `business_caption` summaries and full developer diagnostics in a single click while the locked topology rail preserves execution context.
- **Lightweight Runtime & Testability:** Standard DOM/SVG rendering minimizes CPU/GPU overhead on laptops, supports accessible keyboard traversal, and enables deterministic screenshot diffing.

### Negative / Deliberate Exclusions
- **No 3D Spatial Metaphors:** The interface deliberately excludes isometric floors, 3D particle flows, freeform camera orbits, and spatial "factory" animations. Teams seeking cinematic 3D storytelling must use external presentation media rather than the instrument panel.
- **Strict Viewport Discipline Required:** Fitting rich data tables, provenance excerpts, and a locked topology rail cleanly at `1280x720` demands tight spacing, truncation discipline, and explicit overflow rules rather than infinite zoom-out space.

## Verification Plan

The 2D instrument-panel guarantees are enforced via the **M2 and M4 Playwright Visual Craft Screenshot Gate** at both target desktop viewports:

- **`1440x900` (primary workstation / executive demo viewport)**
- **`1280x720` (compact laptop / video-conferencing share viewport)**

At each gate, automated Playwright checks verify:

1. Approximate 25/75 locked rail-to-workspace allocation with zero horizontal overflow or clipped primary headers.
2. Exact obsidian palette token adherence (`#090D14`, `#111827`, `#1A2234`, `#243047`) and semantic status colors (`#22D3EE`, `#10B981`, `#F59E0B`, `#EF4444`).
3. Presence of `Inter`, `JetBrains Mono`, and `tabular-nums` alignment on numeric metrics and deltas.
4. Declarative SVG `<animateMotion>` edge pulses synced to traversal state and cyclic iteration badges.
5. Legible dual Business / Developer lens rendering across representative artifacts.
6. Zero WebGL `<canvas>` contexts (`webgl` / `webgl2`) or 3D scene bundles.

## Governance

This decision is frozen at Milestone M0. Introducing WebGL, 3D canvas rendering, or replacing the locked `@xyflow/react` + `elkjs` 2D rail requires an explicit human-approved superseding ADR.
