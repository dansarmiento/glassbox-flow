"""Stage 0 synthetic Zipfian generator, topology, and OMOP rollup fixtures (Zero-JVM)."""

from __future__ import annotations

import random
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, Final

from src.contracts.artifacts import SourceManifestArtifact
from src.contracts.schemas import (
    AccessContext,
    AuthMode,
    ColumnValueType,
    NodeKind,
    PipelineMode,
    StageType,
    TableColumnSchema,
    TopologyEdge,
    TopologyNode,
    TopologySpec,
)
from src.sdk.batch_helpers import format_decimal_str
from src.sdk.stage0 import Stage0ManifestBuilder

__all__ = [
    "AGGREGATE_ALLOWED_USD",
    "COHORT_ROLLUP_TOTAL_ROWS",
    "DEFAULT_LINEAGE_KEYS",
    "LAKEHOUSE_REPO_ID",
    "LAKEHOUSE_TOPOLOGY_ID",
    "ZIPFIAN_ALPHA",
    "ZIPFIAN_SEED",
    "ZIPFIAN_TOTAL_ROWS",
    "build_lakehouse_topology",
    "build_stage0_builder",
    "build_stage0_manifest",
    "default_access_context",
    "generate_bronze_zipfian_rows",
    "generate_gold_cohort_rollup_rows",
]

LAKEHOUSE_REPO_ID: Final[str] = "lakehouse-pyspark-migration-kit"
LAKEHOUSE_TOPOLOGY_ID: Final[str] = "topo-lakehouse-showcase-v1"
ZIPFIAN_SEED: Final[int] = 202701
ZIPFIAN_ALPHA: Final[float] = 1.35
ZIPFIAN_TOTAL_ROWS: Final[int] = 1_200_000
COHORT_ROLLUP_TOTAL_ROWS: Final[int] = 480
AGGREGATE_ALLOWED_USD: Final[Decimal] = Decimal("84219504.75")

DEFAULT_LINEAGE_KEYS: Final[dict[str, str]] = {
    "migration_job": "omop_claims_rollup_v2",
    "cohort_id": "omop-hot-01",
    "partition_date": "2026-12-01",
}

_GOLD_COHORT_SPECS: Final[tuple[tuple[str, str, int, str], ...]] = (
    ("omop-hot-01", "Northeast", 48_210, "35372191.99"),
    ("omop-std-02", "Midwest", 18_420, "16843900.95"),
    ("omop-std-03", "South", 14_980, "14317315.81"),
    ("omop-std-04", "West", 11_205, "11790730.67"),
    ("omop-std-05", "Northeast", 4_310, "4210975.23"),
    ("omop-std-06", "West", 1_620, "1640150.10"),
    ("omop-rare-98", "Midwest", 7, "25820.00"),
    ("omop-rare-99", "South", 4, "18420.00"),
)


def default_access_context() -> AccessContext:
    """Return canonical fail-closed Unity Catalog OBO RLS AccessContext (zero raw tokens)."""
    return AccessContext(
        auth_mode=AuthMode.OBO_RLS,
        principal_label="lakehouse_analyst_obo",
        allowed_scopes=[
            "uc:catalog.omop_gold.read",
            "rls:region_northeast",
            "rls:region_midwest",
            "rls:region_south",
            "rls:region_west",
        ],
        masked_columns=["beneficiary_hash", "small_cell_patient_count"],
        has_token_present=True,
        fail_closed_enforced=True,
    )


def build_lakehouse_topology() -> TopologySpec:
    """Construct the 7-node Lakehouse ETL showcase TopologySpec."""
    nodes = [
        TopologyNode(
            node_id="origin_zipfian",
            label="Stage 0: Zipfian 1.2M Synthetic Claims",
            kind=NodeKind.SOURCE,
            stage=StageType.ORIGIN,
            description=(
                "100% synthetic Zipfian OMOP claims generator "
                "(seed=202701, alpha=1.35, logical 1,200,000 rows)."
            ),
            display_meta={"seed": ZIPFIAN_SEED, "alpha": "1.35", "rows": ZIPFIAN_TOTAL_ROWS},
        ),
        TopologyNode(
            node_id="duckdb_pyspark_parity",
            label="DuckDB vs PySpark Parity Transform",
            kind=NodeKind.TRANSFORM,
            stage=StageType.SILVER,
            description=(
                "Certifies $0.00 decimal_str parity across $84,219,504.75 aggregate claims, "
                "SHA-256 checksum equality, and OMOP <10 small-cell suppression."
            ),
            display_meta={"parity_delta_usd": "0.00", "suppressed_cells": 2},
        ),
        TopologyNode(
            node_id="spark_explain_gate",
            label="Spark EXPLAIN FORMATTED Gate",
            kind=NodeKind.GUARDRAIL,
            stage=StageType.GOLD,
            description=(
                "Static plan gate verifying SortMergeJoin -> BroadcastHashJoin conversion, "
                "AQE skew partition splitting, and Delta Lake partition pruning."
            ),
            display_meta={"language": "spark_plan", "aqe_skew": True},
        ),
        TopologyNode(
            node_id="delta_perf_benchmark",
            label="Delta Performance & Skew Benchmarks",
            kind=NodeKind.TRANSFORM,
            stage=StageType.GOLD,
            description=(
                "Evaluates all 4 MetricCompare chart hints: bar_pair runtime (1.72x), "
                "partition_bars skew share, grid_skip Delta pruning (71.4%), and SLA gauge."
            ),
            display_meta={"speedup": "1.72x", "files_skipped_pct": "71.4%", "charts": 4},
        ),
        TopologyNode(
            node_id="executive_visual_pack",
            label="Executive Lakehouse Visual Pack",
            kind=NodeKind.TRANSFORM,
            stage=StageType.GOLD,
            description=(
                "Publishes all 3 RichVisual renderers: dual-panel Obsidian Plotly chart, "
                "synthetic US regional GeoJSON map, and Executive Scorecard markdown table."
            ),
            display_meta={"renderers": 3, "theme": "obsidian"},
        ),
        TopologyNode(
            node_id="obo_rls_guardrail",
            label="Fail-Closed OBO RLS Guardrail",
            kind=NodeKind.GUARDRAIL,
            stage=StageType.GUARDRAIL,
            description=(
                "Enforces Unity Catalog On-Behalf-Of row-level security "
                "with zero raw token propagation."
            ),
            display_meta={"auth_mode": "obo_rls", "fail_closed": True},
        ),
        TopologyNode(
            node_id="gold_omop_serving",
            label="Gold OMOP Rollup Serving Sink",
            kind=NodeKind.SINK,
            stage=StageType.SERVING,
            description="Publishes parity-certified Gold OMOP claims rollup with audit lineage.",
            display_meta={"table": "gold_omop_claims_rollup", "commit_version": 42},
        ),
    ]
    edges = [
        TopologyEdge(
            edge_id="lh-sc-e-1",
            source="origin_zipfian",
            target="duckdb_pyspark_parity",
            label="1.2M Zipfian rows",
            is_cyclic=False,
        ),
        TopologyEdge(
            edge_id="lh-sc-e-2",
            source="duckdb_pyspark_parity",
            target="spark_explain_gate",
            label="$0.00 parity",
            is_cyclic=False,
        ),
        TopologyEdge(
            edge_id="lh-sc-e-3",
            source="spark_explain_gate",
            target="delta_perf_benchmark",
            label="AQE + BHJ pass",
            is_cyclic=False,
        ),
        TopologyEdge(
            edge_id="lh-sc-e-4",
            source="delta_perf_benchmark",
            target="executive_visual_pack",
            label="1.72x / 71.4%",
            is_cyclic=False,
        ),
        TopologyEdge(
            edge_id="lh-sc-e-5",
            source="executive_visual_pack",
            target="obo_rls_guardrail",
            label="3 visual specs",
            is_cyclic=False,
        ),
        TopologyEdge(
            edge_id="lh-sc-e-6",
            source="obo_rls_guardrail",
            target="gold_omop_serving",
            label="OBO RLS pass",
            is_cyclic=False,
        ),
    ]
    return TopologySpec(
        topology_id=LAKEHOUSE_TOPOLOGY_ID,
        pipeline_mode=PipelineMode.ETL,
        declares_synthetic_origin=True,
        nodes=nodes,
        edges=edges,
    )


def generate_bronze_zipfian_rows(count: int = 30) -> list[dict[str, Any]]:
    """Deterministically synthesize bronze OMOP claims rows using seed=202701, alpha=1.35."""
    if count < 6:
        raise ValueError("count must be >= 6 to include hot, standard, and rare synthetic cohorts.")

    rng = random.Random(ZIPFIAN_SEED)
    cohort_pool = [(cohort_id, region) for cohort_id, region, _, _ in _GOLD_COHORT_SPECS]
    weights = [1.0 / ((rank + 1) ** ZIPFIAN_ALPHA) for rank in range(len(cohort_pool))]
    total_weight = sum(weights)
    cumulative: list[float] = []
    running = 0.0
    for weight in weights:
        running += weight / total_weight
        cumulative.append(running)

    rows: list[dict[str, Any]] = [
        {
            "claim_id": "syn-clm-000001",
            "cohort_id": "omop-hot-01",
            "region": "Northeast",
            "allowed_amount_usd": format_decimal_str(Decimal("425.50")),
            "service_month": "2026-12",
        },
        {
            "claim_id": "syn-clm-000002",
            "cohort_id": "omop-std-02",
            "region": "Midwest",
            "allowed_amount_usd": format_decimal_str(Decimal("812.75")),
            "service_month": "2026-12",
        },
        {
            "claim_id": "syn-clm-000003",
            "cohort_id": "omop-hot-01",
            "region": "Northeast",
            "allowed_amount_usd": format_decimal_str(Decimal("1140.25")),
            "service_month": "2026-12",
        },
        {
            "claim_id": "syn-clm-000004",
            "cohort_id": "omop-std-03",
            "region": "South",
            "allowed_amount_usd": format_decimal_str(Decimal("635.00")),
            "service_month": "2026-12",
        },
        {
            "claim_id": "syn-clm-000005",
            "cohort_id": "omop-rare-98",
            "region": "Midwest",
            "allowed_amount_usd": format_decimal_str(Decimal("3688.57")),
            "service_month": "2026-12",
        },
        {
            "claim_id": "syn-clm-000006",
            "cohort_id": "omop-rare-99",
            "region": "South",
            "allowed_amount_usd": format_decimal_str(Decimal("4605.00")),
            "service_month": "2026-12",
        },
    ]

    for idx in range(len(rows) + 1, count + 1):
        draw = rng.random()
        chosen_idx = len(cohort_pool) - 1
        for candidate_idx, cutoff in enumerate(cumulative):
            if draw <= cutoff:
                chosen_idx = candidate_idx
                break
        cohort_id, region = cohort_pool[chosen_idx]
        cents = rng.randint(12_500, 385_000)
        amount = Decimal(cents) / Decimal(100)
        rows.append(
            {
                "claim_id": f"syn-clm-{idx:06d}",
                "cohort_id": cohort_id,
                "region": region,
                "allowed_amount_usd": format_decimal_str(amount),
                "service_month": "2026-12",
            }
        )

    return rows


def generate_gold_cohort_rollup_rows() -> list[dict[str, Any]]:
    """Return deterministic Gold OMOP cohort rollup rows summing to exact $84,219,504.75."""
    rows: list[dict[str, Any]] = []
    running_total = Decimal("0.00")
    for cohort_id, region, patient_count, amount_str in _GOLD_COHORT_SPECS:
        formatted_amount = format_decimal_str(Decimal(amount_str))
        running_total += Decimal(formatted_amount)
        rows.append(
            {
                "cohort_id": cohort_id,
                "region": region,
                "patient_count": patient_count,
                "total_allowed_usd": formatted_amount,
                "parity_delta_usd": format_decimal_str(Decimal("0.00")),
            }
        )

    if running_total != AGGREGATE_ALLOWED_USD:
        raise ValueError(
            f"Cohort rollup aggregate ({running_total}) diverged from {AGGREGATE_ALLOWED_USD}."
        )
    return rows


def build_stage0_builder(
    *,
    lineage_keys: Mapping[str, str] | None = None,
    max_sample_rows: int = 12,
) -> Stage0ManifestBuilder:
    """Build Stage 0 SourceManifestBuilder with Zipfian synthetic attestation and <=25 row cap."""
    resolved_lineage = dict(DEFAULT_LINEAGE_KEYS)
    if lineage_keys is not None:
        resolved_lineage.update(lineage_keys)

    bronze_rows = generate_bronze_zipfian_rows(count=30)
    bronze_columns = [
        TableColumnSchema(name="claim_id", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="cohort_id", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(name="region", value_type=ColumnValueType.STRING, nullable=False),
        TableColumnSchema(
            name="allowed_amount_usd",
            value_type=ColumnValueType.DECIMAL_STR,
            nullable=False,
        ),
        TableColumnSchema(name="service_month", value_type=ColumnValueType.STRING, nullable=False),
    ]

    return (
        Stage0ManifestBuilder()
        .with_attestation(
            is_synthetic=True,
            verified_by="glassbox_origin_validator_v1",
            badge_label="100% SYNTHETIC ZIPFIAN — ZERO PHI",
        )
        .with_generator(
            tool="ZipfianSyntheticGenerator",
            version="1.4.0",
            seed=ZIPFIAN_SEED,
            parameters={
                "alpha": ZIPFIAN_ALPHA,
                "row_count": ZIPFIAN_TOTAL_ROWS,
                "hot_key_share": 0.42,
                "cohorts": COHORT_ROLLUP_TOTAL_ROWS,
            },
        )
        .add_prep_step(
            step_id="lh-prep-01",
            name="Zipfian Claims Skew Generation",
            description=(
                "Synthesize 1,200,000 skewed OMOP claims rows with seed=202701 and alpha=1.35."
            ),
            record_count_out=ZIPFIAN_TOTAL_ROWS,
        )
        .add_prep_step(
            step_id="lh-prep-02",
            name="DECIMAL(18,2) Monetary Canonicalization",
            description=(
                "Normalize all monetary columns to fixed-point decimal_str without floats."
            ),
            record_count_out=ZIPFIAN_TOTAL_ROWS,
        )
        .add_prep_step(
            step_id="lh-prep-03",
            name="OMOP Small-Cell Privacy Policy Tagging",
            description=(
                "Flag cohorts with patient_count < 10 for mandatory <10 (Suppressed) masking."
            ),
            record_count_out=ZIPFIAN_TOTAL_ROWS,
        )
        .add_quality_gate(
            gate_id="lh-dqd-01",
            gate_name="Zipfian Row Count & Deterministic Seed Audit",
            passed=True,
            checked_records=ZIPFIAN_TOTAL_ROWS,
            failed_records=0,
            details="Verified exactly 1,200,000 logical rows from seed=202701 (alpha=1.35).",
        )
        .add_quality_gate(
            gate_id="lh-dqd-02",
            gate_name="Decimal Precision Monetary Column Audit",
            passed=True,
            checked_records=ZIPFIAN_TOTAL_ROWS,
            failed_records=0,
            details="All allowed_amount_usd cells validated as canonical DECIMAL(18,2) strings.",
        )
        .add_quality_gate(
            gate_id="lh-dqd-03",
            gate_name="Zero-PHI & Cohort Key Completeness Gate",
            passed=True,
            checked_records=ZIPFIAN_TOTAL_ROWS,
            failed_records=0,
            details="Zero PHI identifiers detected; 100% cohort_id keys populated.",
        )
        .add_entity_snapshot(
            table_name="bronze_zipf_omop_claims",
            primary_key="claim_id",
            lineage_key_field="cohort_id",
            columns=bronze_columns,
            rows=bronze_rows,
            total_rows=ZIPFIAN_TOTAL_ROWS,
            lineage_keys=resolved_lineage,
            max_rows=max_sample_rows,
        )
        .with_display_meta(
            {
                "seed": ZIPFIAN_SEED,
                "alpha": "1.35",
                "rows": ZIPFIAN_TOTAL_ROWS,
                "hot_key_share": "0.42",
            }
        )
    )


def build_stage0_manifest(
    *,
    lineage_keys: Mapping[str, str] | None = None,
    max_sample_rows: int = 12,
) -> SourceManifestArtifact:
    """Build and return the frozen Stage 0 C3 SourceManifestArtifact."""
    return build_stage0_builder(
        lineage_keys=lineage_keys,
        max_sample_rows=max_sample_rows,
    ).build()
