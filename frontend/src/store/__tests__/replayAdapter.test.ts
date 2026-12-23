import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { GlassboxAgUiEvent, TextProvenanceArtifact } from "../../contracts/generated";
import {
  getGlassboxMetadata,
  getStateDeltaOps,
  getStepName,
  getToolCallFields,
  isArtifactEmittedPayload,
  isEdgeTraversedPayload,
  isGuardrailEvaluatedPayload,
  isOriginManifestPayload,
  isTopologyDeclaredPayload,
} from "../eventGuards";
import {
  createInitialReducerState,
  parseNdjsonTrace,
  reduceEventsToFrames,
  reduceNextEvent,
  type TraceManifest,
} from "../replayAdapter";
import { applyJsonPatch, applyJsonPatchSafe } from "../rfc6902";
import {
  BANNED_LEGACY_PORTS,
  isValidTelemetryUrl,
  resolveTelemetryLinks,
} from "../telemetryLinks";
import { useGlassboxStore } from "../useGlassboxStore";

function loadFixtureRaw(filename: string): string {
  const fixturePath = path.resolve(process.cwd(), "..", "fixtures", filename);
  return readFileSync(fixturePath, "utf-8");
}

function loadFixtureEvents(filename: string): GlassboxAgUiEvent[] {
  return parseNdjsonTrace(loadFixtureRaw(filename));
}

describe("eventGuards", () => {
  it("validates frozen Glassbox AG-UI events from prior_auth_golden", () => {
    const events = loadFixtureEvents("prior_auth_golden.gbx.ndjson");
    expect(events).toHaveLength(26);

    for (const ev of events) {
      expect(getGlassboxMetadata(ev)).not.toBeNull();
    }

    expect(isTopologyDeclaredPayload(events[1]?.value)).toBe(true);
    expect(isOriginManifestPayload(events[2]?.value)).toBe(true);
    expect(isArtifactEmittedPayload(events[3]?.value)).toBe(true);
    expect(isEdgeTraversedPayload(events[4]?.value)).toBe(true);
    expect(getStepName(events[5]!)).toBe("silver_phi_scrub");
    expect(isGuardrailEvaluatedPayload(events[6]?.value)).toBe(true);
    expect(getToolCallFields(events[9]!)?.toolCallName).toBe("fastmcp.cms_policy_lookup");
    expect(getStateDeltaOps(events[18]!)).toHaveLength(4);
  });
});

describe("rfc6902 immutable patch applier", () => {
  it("performs lenient upsert on replace when target path does not exist yet", () => {
    const base: Record<string, unknown> = {};
    const next = applyJsonPatch(base, [
      { op: "replace", path: "/iteration", value: 2 },
      { op: "replace", path: "/conservative_therapy_met", value: false },
      { op: "replace", path: "/nested/disposition", value: "ESCALATE_HUMAN" },
    ]);

    expect(base).toEqual({});
    expect(next).toEqual({
      iteration: 2,
      conservative_therapy_met: false,
      nested: { disposition: "ESCALATE_HUMAN" },
    });
  });

  it("supports add, remove, replace, move, copy, test and RFC 6901 unescaping immutably", () => {
    const original = {
      status: "PENDING",
      tags: ["a", "b"],
      "a/b": { "c~d": 1 },
    };

    const result = applyJsonPatch(original, [
      { op: "test", path: "/status", value: "PENDING" },
      { op: "add", path: "/tags/-", value: "c" },
      { op: "copy", from: "/a~1b/c~0d", path: "/copied" },
      { op: "move", from: "/status", path: "/final_status" },
      { op: "replace", path: "/final_status", value: "ESCALATE_HUMAN" },
      { op: "remove", path: "/tags/0" },
    ]);

    expect(original.status).toBe("PENDING");
    expect(original.tags).toEqual(["a", "b"]);
    expect(result).toEqual({
      final_status: "ESCALATE_HUMAN",
      tags: ["b", "c"],
      "a/b": { "c~d": 1 },
      copied: 1,
    });
  });

  it("reports failure on mismatched test operation in applyJsonPatchSafe", () => {
    const res = applyJsonPatchSafe({ count: 1 }, [{ op: "test", path: "/count", value: 2 }]);
    expect(res.error).toContain('RFC 6902 "test" assertion failed');
    expect(res.state).toEqual({ count: 1 });
  });

  it("blocks prototype pollution across add, replace, remove, move, and copy operations", () => {
    const base: Record<string, unknown> = { status: "PENDING", nested: { ok: true } };

    // 1. add /__proto__/polluted
    const addProto = applyJsonPatchSafe(base, [
      { op: "add", path: "/__proto__/polluted", value: true },
    ]);
    expect(addProto.error).not.toBeNull();
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(Object.prototype.hasOwnProperty.call(Object.prototype, "polluted")).toBe(false);
    expect(addProto.state).toEqual(base);

    // 2. replace /__proto__/polluted
    const replaceProtoProp = applyJsonPatchSafe(base, [
      { op: "replace", path: "/__proto__/polluted", value: "pwned" },
    ]);
    expect(replaceProtoProp.error).not.toBeNull();
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(replaceProtoProp.state).toEqual(base);

    // 3. replace /__proto__
    const replaceProto = applyJsonPatchSafe(base, [
      { op: "replace", path: "/__proto__", value: { polluted: true } },
    ]);
    expect(replaceProto.error).not.toBeNull();
    expect(Object.getPrototypeOf(replaceProto.state)).toBe(Object.prototype);
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(replaceProto.state).toEqual(base);

    // 4. add /constructor/prototype/polluted
    const addConstructorProto = applyJsonPatchSafe(base, [
      { op: "add", path: "/constructor/prototype/polluted", value: true },
    ]);
    expect(addConstructorProto.error).not.toBeNull();
    expect(({} as Record<string, unknown>).polluted).toBeUndefined();
    expect(addConstructorProto.state).toEqual(base);

    // 5. remove /__proto__/toString
    const removeProtoToString = applyJsonPatchSafe(base, [
      { op: "remove", path: "/__proto__/toString" },
    ]);
    expect(removeProtoToString.error).not.toBeNull();
    expect(typeof ({}).toString).toBe("function");
    expect(removeProtoToString.state).toEqual(base);

    // 6. move and copy with poisoned "from" or "path"
    const moveFromProto = applyJsonPatchSafe(base, [
      { op: "move", from: "/__proto__/toString", path: "/stolen" },
    ]);
    expect(moveFromProto.error).not.toBeNull();
    expect(typeof ({}).toString).toBe("function");
    expect(moveFromProto.state).toEqual(base);

    const moveToProto = applyJsonPatchSafe(base, [
      { op: "move", from: "/status", path: "/__proto__/x" },
    ]);
    expect(moveToProto.error).not.toBeNull();
    expect(({} as Record<string, unknown>).x).toBeUndefined();
    expect(moveToProto.state).toEqual(base);

    const copyFromProto = applyJsonPatchSafe(base, [
      { op: "copy", from: "/__proto__/toString", path: "/copied" },
    ]);
    expect(copyFromProto.error).not.toBeNull();
    expect(typeof ({}).toString).toBe("function");
    expect(copyFromProto.state).toEqual(base);

    const copyToProto = applyJsonPatchSafe(base, [
      { op: "copy", from: "/status", path: "/__proto__/x" },
    ]);
    expect(copyToProto.error).not.toBeNull();
    expect(({} as Record<string, unknown>).x).toBeUndefined();
    expect(copyToProto.state).toEqual(base);
  });
});

describe("telemetryLinks validator", () => {
  it("rejects all banned legacy ports, non-http(s) schemes, and URL credentials", () => {
    for (const port of BANNED_LEGACY_PORTS) {
      expect(isValidTelemetryUrl(`http://127.0.0.1:${port}/traces/abc`)).toBe(false);
    }
    expect(isValidTelemetryUrl("javascript:alert(1)")).toBe(false);
    expect(isValidTelemetryUrl("file:///tmp/trace.json")).toBe(false);

    const urlWithAuth = new URL("http://127.0.0.1:5050/traces");
    urlWithAuth.username = "synthetic";
    urlWithAuth.password = "placeholder";
    expect(isValidTelemetryUrl(urlWithAuth.toString())).toBe(false);

    expect(isValidTelemetryUrl("http://127.0.0.1:5050/#/experiments/1/traces/tr-1")).toBe(true);
    expect(isValidTelemetryUrl("http://127.0.0.1:6007/projects/glassbox/traces/abc")).toBe(true);
  });

  it("constructs fallback URLs from manifest base URIs when trace IDs exist without deep links", () => {
    const resolved = resolveTelemetryLinks(
      {
        mlflow_trace_id: "tr-pa-syn-00412",
        otel_trace_id: "4bf92f3577b34da6a3ce929d0e0e4736",
        otel_span_id: "00f067aa0ba90001",
      },
      {
        mlflow_uri: "http://127.0.0.1:5050",
        phoenix_uri: "http://127.0.0.1:6007",
      },
    );

    expect(resolved.mlflowUrl).toBe("http://127.0.0.1:5050/#/traces/tr-pa-syn-00412");
    expect(resolved.phoenixUrl).toBe(
      "http://127.0.0.1:6007/projects/glassbox/traces/4bf92f3577b34da6a3ce929d0e0e4736",
    );
    expect(resolved.rejectedUrls).toHaveLength(0);
  });

  it("drops poisoned deep links targeting banned legacy ports", () => {
    const resolved = resolveTelemetryLinks({
      mlflow_trace_id: "tr-1",
      otel_trace_id: "otel-1",
      deep_links: {
        mlflow_url: "http://127.0.0.1:5000/#/traces/tr-1",
        phoenix_url: "http://127.0.0.1:6006/traces/otel-1",
      },
    });

    expect(resolved.mlflowUrl).toBeNull();
    expect(resolved.phoenixUrl).toBeNull();
    expect(resolved.rejectedUrls).toHaveLength(2);
  });
});

describe("replayAdapter on prior_auth_golden.gbx.ndjson", () => {
  const events = loadFixtureEvents("prior_auth_golden.gbx.ndjson");
  const reduced = reduceEventsToFrames(events);

  it("produces 26 frames 1:1 with events and upserts Stage 0 without duplication", () => {
    expect(reduced.frames).toHaveLength(26);
    expect(reduced.stage0ArtifactFrameIndex).toBe(3);
    expect(reduced.stage0NodeId).toBe("origin_synthea");

    const originNode = reduced.nodes.origin_synthea;
    expect(originNode?.artifactIds).toEqual(["art-pa-origin-001"]);
    expect(originNode?.artifactIdsByIteration[1]).toEqual(["art-pa-origin-001"]);
    expect(originNode?.artifactFramesByIteration[1]).toEqual([2, 3]);
    expect(reduced.artifactOrder.filter((id) => id === "art-pa-origin-001")).toHaveLength(1);

    const enriched = reduced.artifactsById["art-pa-origin-001"];
    expect(enriched?.envelope.frame_index).toBe(3);
    expect(enriched?.envelope.business_caption).toContain("13/13 Kahn DQD");
    expect(enriched?.envelope.dev_notes).toContain("syn-p-00412");
    expect(enriched?.envelope.role).toBe("input");
    expect(enriched?.envelope.display_meta).toEqual({ dqd_checks: "13/13", policies: 8 });
  });

  it("tracks iteration-keyed (node_id, iteration) history across cyclic retry", () => {
    const evalNode = reduced.nodes.langgraph_policy_eval;
    expect(evalNode).toBeDefined();
    expect(evalNode?.iterations).toEqual([1, 2]);
    expect(evalNode?.lastFrameByIteration[1]).toBe(15);
    expect(evalNode?.lastFrameByIteration[2]).toBe(20);
    expect(evalNode?.artifactIdsByIteration[1]).toBeUndefined();
    expect(evalNode?.artifactFramesByIteration[1]).toBeUndefined();
    expect(evalNode?.artifactIdsByIteration[2]).toEqual(["art-pa-text-002", "art-pa-state-003"]);
    expect(evalNode?.artifactFramesByIteration[2]).toEqual([17, 19]);
  });

  it("maintains exact edge pulsing and RUN_FINISHED sink settling invariants", () => {
    // Stage 0 frames 0..3 have ZERO pulsing edges.
    for (let i = 0; i <= 3; i += 1) {
      const edges = Object.values(reduced.frames[i]?.edges ?? {});
      expect(edges.some((edge) => edge.isPulsing)).toBe(false);
    }

    // Frame 17 (TextProvenanceView) retains pulse on cyclic retry edge e-eval-retry.
    const frame17 = reduced.frames[17];
    expect(frame17?.currentArtifactId).toBe("art-pa-text-002");
    expect(frame17?.latestTraversedEdgeId).toBe("e-eval-retry");
    expect(frame17?.edges["e-eval-retry"]?.isPulsing).toBe(true);
    expect(frame17?.edges["e-eval-retry"]?.isCyclic).toBe(true);
    expect(frame17?.edges["e-eval-retry"]?.lastIteration).toBe(2);
    expect(frame17?.edges["e-eval-retry"]?.traversedCount).toBe(1);

    // Frame 24 (HitlDecisionView) retains pulse on incoming edge e-guard-hitl.
    const frame24 = reduced.frames[24];
    expect(frame24?.currentArtifactId).toBe("art-pa-hitl-004");
    expect(frame24?.edges["e-guard-hitl"]?.isPulsing).toBe(true);

    // Frame 25 (RUN_FINISHED) settles e-hitl-sink cleanly without fabricating a traversal or pulse.
    const frame25 = reduced.frames[25];
    expect(frame25?.edges["e-hitl-sink"]?.isSettled).toBe(true);
    expect(frame25?.edges["e-hitl-sink"]?.isPulsing).toBe(false);
    expect(frame25?.edges["e-hitl-sink"]?.traversedCount).toBe(0);
    expect(Object.values(frame25?.edges ?? {}).some((e) => e.isPulsing)).toBe(false);
    expect(frame25?.nodes.sink_review_queue?.status).toBe("settled");
  });

  it("reconstructs STATE_DELTA (frame 18) without STATE_SNAPSHOT and populates json_state context", () => {
    const frame18 = reduced.frames[18];
    expect(frame18?.eventType).toBe("STATE_DELTA");
    expect(frame18?.reconstructedState).toEqual({
      iteration: 2,
      conservative_therapy_met: false,
      contradiction_detected: true,
      candidate_disposition: "ESCALATE_HUMAN",
    });

    const stateArtifact = reduced.artifactsById["art-pa-state-003"];
    expect(stateArtifact?.reconstructedState?.before).toEqual({
      iteration: 1,
      conservative_therapy_met: null,
      contradiction_detected: false,
      candidate_disposition: "PENDING",
    });
    expect(stateArtifact?.reconstructedState?.after).toEqual({
      iteration: 2,
      conservative_therapy_met: false,
      contradiction_detected: true,
      candidate_disposition: "ESCALATE_HUMAN",
    });
  });

  it("indexes all HitlDecisionView and guardrail evidence_refs to exact frames and docIds", () => {
    expect(reduced.evidenceIndex["art-pa-text-002"]).toMatchObject({
      artifactId: "art-pa-text-002",
      frameIndex: 17,
    });
    expect(reduced.evidenceIndex["doc-pcp-00412"]).toEqual({
      artifactId: "art-pa-text-002",
      frameIndex: 17,
      nodeId: "langgraph_policy_eval",
      docId: "doc-pcp-00412",
    });
    expect(reduced.evidenceIndex["doc-pt-00412"]).toEqual({
      artifactId: "art-pa-text-002",
      frameIndex: 17,
      nodeId: "langgraph_policy_eval",
      docId: "doc-pt-00412",
    });
    expect(reduced.evidenceIndex["CMS-LCD-L33721"]).toMatchObject({
      artifactId: "art-pa-origin-001",
      frameIndex: 3,
    });
    expect(reduced.evidenceIndex["rule-zero-math-pt-days"]).toMatchObject({
      artifactId: "art-pa-text-002",
      frameIndex: 17,
    });
  });
});

describe("replayAdapter on lakehouse_golden.gbx.ndjson", () => {
  const events = loadFixtureEvents("lakehouse_golden.gbx.ndjson");
  const reduced = reduceEventsToFrames(events);

  it("produces 14 frames, upserts Stage 0, supports multi-artifact benchmark node, and settles lh-e-5", () => {
    expect(reduced.frames).toHaveLength(14);
    expect(reduced.stage0ArtifactFrameIndex).toBe(3);
    expect(reduced.nodes.origin_zipfian?.artifactIds).toEqual(["art-lh-origin-001"]);
    expect(reduced.nodes.delta_perf_benchmark?.artifactIds).toEqual([
      "art-lh-metric-004",
      "art-lh-visual-005",
    ]);

    const frame13 = reduced.frames[13];
    expect(frame13?.edges["lh-e-5"]?.isSettled).toBe(true);
    expect(frame13?.edges["lh-e-5"]?.isPulsing).toBe(false);
    expect(frame13?.edges["lh-e-5"]?.traversedCount).toBe(0);
    expect(frame13?.nodes.gold_omop_serving?.status).toBe("settled");

    expect(reduced.evidenceIndex["art-lh-table-002"]).toMatchObject({
      artifactId: "art-lh-table-002",
      frameIndex: 5,
    });
  });
});

describe("useGlassboxStore integration with relative ./traces/ fetch & navigation", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    useGlassboxStore.setState({
      manifest: null,
      manifestLoading: false,
      manifestError: null,
      traceLoading: false,
      traceError: null,
      activeTraceId: null,
      frames: [],
      reducerState: createInitialReducerState(),
      stepIndex: 0,
      lens: "customer",
      railExpanded: false,
      railLocked: true,
      activeLineageKey: null,
      focusedDocId: null,
      isPlaying: false,
    });
  });

  it("fetches relative ./traces/manifest.json, lands on Stage 0 frame 3, and navigates iterations & evidence refs", async () => {
    const priorAuthNdjson = loadFixtureRaw("prior_auth_golden.gbx.ndjson");
    const manifest: TraceManifest = {
      schema_version: "glassbox.v1.1",
      generated_at: "2026-12-23T12:30:00Z",
      mode: "static_replay",
      default_trace_id: "prior_auth_golden",
      telemetry_base_uris: {
        mlflow_uri: "http://127.0.0.1:5050",
        phoenix_uri: "http://127.0.0.1:6007",
      },
      traces: [
        {
          id: "prior_auth_golden",
          file: "prior_auth_golden.gbx.ndjson",
          title: "Prior Auth Clinical Review (syn-p-00412)",
          repo_id: "databricks-hls-prior-auth-agent",
          topology_id: "topo-prior-auth-v1",
          pipeline_mode: "hybrid",
          event_count: 26,
          byte_size: priorAuthNdjson.length,
          sha256: "abc123",
          is_synthetic_verified: true,
          zero_phi_badge: "100% SYNTHETIC — ZERO PHI",
          artifact_types_present: [
            "source_manifest",
            "code_gate",
            "text_provenance",
            "json_state",
            "hitl_decision",
          ],
          lineage_keys: {
            patient_id: "syn-p-00412",
            encounter_id: "syn-enc-9001",
            request_id: "pa-req-00412",
          },
        },
      ],
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "./traces/manifest.json") {
        return new Response(JSON.stringify(manifest), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "./traces/prior_auth_golden.gbx.ndjson") {
        return new Response(priorAuthNdjson, {
          status: 200,
          headers: { "Content-Type": "application/x-ndjson" },
        });
      }
      return new Response("Not Found", { status: 404 });
    });

    vi.stubGlobal("fetch", fetchMock);

    await useGlassboxStore.getState().loadManifest();

    expect(fetchMock).toHaveBeenCalledWith("./traces/manifest.json", { cache: "no-cache" });
    expect(fetchMock).toHaveBeenCalledWith("./traces/prior_auth_golden.gbx.ndjson", {
      cache: "no-cache",
    });

    // Default initial load lands directly on enriched Stage 0 Origin view (Frame 3).
    expect(useGlassboxStore.getState().stepIndex).toBe(3);
    expect(useGlassboxStore.getState().frames).toHaveLength(26);

    // Clicking Run 1/2 jumps to iter 1 frame 15 without losing iter 2 in reducerState.
    useGlassboxStore.getState().jumpToNodeIteration("langgraph_policy_eval", 1);
    expect(useGlassboxStore.getState().stepIndex).toBe(15);
    expect(useGlassboxStore.getState().reducerState.nodes.langgraph_policy_eval?.iterations).toEqual([
      1, 2,
    ]);

    // Clicking Run 2/2 jumps to iter 2's latest artifact frame (Frame 19).
    useGlassboxStore.getState().jumpToNodeIteration("langgraph_policy_eval", 2);
    expect(useGlassboxStore.getState().stepIndex).toBe(19);

    // Jumping to an evidence ref focuses docId and lands on Frame 17.
    useGlassboxStore.getState().jumpToEvidenceRef("doc-pt-00412");
    expect(useGlassboxStore.getState().stepIndex).toBe(17);
    expect(useGlassboxStore.getState().focusedDocId).toBe("doc-pt-00412");

    // Incremental appendEvent works for M3 live SSE readiness.
    const sampleEvent = loadFixtureEvents("prior_auth_golden.gbx.ndjson")[0]!;
    const incremental = reduceNextEvent(createInitialReducerState(), sampleEvent);
    expect(incremental.frames).toHaveLength(1);
    useGlassboxStore.getState().setStep(25);
    useGlassboxStore.getState().appendEvent(sampleEvent, true);
    expect(useGlassboxStore.getState().frames).toHaveLength(27);
    expect(useGlassboxStore.getState().stepIndex).toBe(26);
  });

  it("preserves Stage 0 same-iteration merge and per-iteration jump targets when retries reuse the same artifact_id", () => {
    const baseEvents = loadFixtureEvents("prior_auth_golden.gbx.ndjson");
    const iter2TextEvent = baseEvents[17]!;
    const iter2Metadata = getGlassboxMetadata(iter2TextEvent)!;
    const iter2Value = iter2TextEvent.value as Record<string, unknown>;
    const iter2Payload = iter2Value.payload as TextProvenanceArtifact;

    const iter1Caption =
      "Iteration 1 preliminary policy read: PCP asserts 6 weeks of PT prior to contradiction check.";
    const iter1Payload: TextProvenanceArtifact = {
      ...iter2Payload,
      display_meta: { authors_compared: 1, contradiction: false, elapsed_days: 42 },
      deterministic_rule_eval: {
        ...iter2Payload.deterministic_rule_eval!,
        computed_value: 42,
        passed: true,
      },
    };

    const splicedIter1Event: GlassboxAgUiEvent = {
      ...iter2TextEvent,
      timestamp: (iter2TextEvent.timestamp ?? 1798027251000) - 4500,
      metadata: {
        glassbox: {
          ...iter2Metadata,
          iteration: 1,
          emitted_at: "2026-12-23T12:00:46Z",
        },
      },
      value: {
        ...iter2Value,
        artifact_id: "art-pa-text-002",
        business_caption: iter1Caption,
        dev_notes: "Iteration 1 draft text provenance before cyclic retry.",
        display_meta: { iteration: 1, grounding_verified: true },
        payload: iter1Payload,
      },
    };

    // Splice Iteration 1 emission right after Frame 15 (STEP_STARTED iter 1) and before Frame 16 (retry edge).
    const splicedEvents: GlassboxAgUiEvent[] = [
      ...baseEvents.slice(0, 16),
      splicedIter1Event,
      ...baseEvents.slice(16),
    ];

    const reduced = reduceEventsToFrames(splicedEvents);

    // 1. Stage 0 same-iteration duplicate artifact_id still merges cleanly into 1 entry without duplication.
    expect(reduced.stage0ArtifactFrameIndex).toBe(3);
    expect(reduced.artifactOrder.filter((id) => id === "art-pa-origin-001")).toHaveLength(1);
    expect(reduced.nodes.origin_synthea?.artifactIds).toEqual(["art-pa-origin-001"]);
    expect(reduced.nodes.origin_synthea?.artifactIdsByIteration[1]).toEqual(["art-pa-origin-001"]);
    expect(reduced.nodes.origin_synthea?.artifactFramesByIteration[1]).toEqual([2, 3]);
    expect(reduced.artifactsById["art-pa-origin-001"]?.envelope.business_caption).toContain(
      "13/13 Kahn DQD",
    );

    // 2. Per-iteration artifact frames remain isolated across the reused artifact_id ("art-pa-text-002").
    const evalNode = reduced.nodes.langgraph_policy_eval;
    expect(evalNode?.artifactFramesByIteration[1]).toEqual([16]);
    expect(evalNode?.artifactFramesByIteration[2]).toEqual([18, 20]);

    useGlassboxStore.setState({
      frames: reduced.frames,
      reducerState: reduced,
      stepIndex: 3,
      activeTraceId: "prior_auth_spliced_retry",
    });

    // Jumping to Stage 0 iteration 1 lands on enriched frame 3.
    useGlassboxStore.getState().jumpToNodeIteration("origin_synthea", 1);
    expect(useGlassboxStore.getState().stepIndex).toBe(3);

    // Clicking Run 1/2 lands on Iteration 1's exact frame (16) with Iteration 1's historical caption and payload intact.
    useGlassboxStore.getState().jumpToNodeIteration("langgraph_policy_eval", 1);
    expect(useGlassboxStore.getState().stepIndex).toBe(16);
    const iter1Frame = useGlassboxStore.getState().frames[16]!;
    expect(iter1Frame.activeIteration).toBe(1);
    expect(iter1Frame.activeNodeId).toBe("langgraph_policy_eval");
    expect(iter1Frame.currentArtifactId).toBe("art-pa-text-002");
    const iter1Record = iter1Frame.artifactsById["art-pa-text-002"];
    expect(iter1Record?.envelope.iteration).toBe(1);
    expect(iter1Record?.envelope.frame_index).toBe(16);
    expect(iter1Record?.envelope.business_caption).toBe(iter1Caption);
    expect(
      (iter1Record?.artifact as TextProvenanceArtifact).deterministic_rule_eval?.computed_value,
    ).toBe(42);

    // Clicking Run 2/2 lands on Iteration 2's exact latest artifact frame (20) with activeIteration === 2,
    // and Iteration 2's art-pa-text-002 frame (18) holds Iteration 2's caption and payload.
    useGlassboxStore.getState().jumpToNodeIteration("langgraph_policy_eval", 2);
    expect(useGlassboxStore.getState().stepIndex).toBe(20);
    const iter2LatestFrame = useGlassboxStore.getState().frames[20]!;
    expect(iter2LatestFrame.activeIteration).toBe(2);
    expect(iter2LatestFrame.activeNodeId).toBe("langgraph_policy_eval");

    const iter2TextFrame = useGlassboxStore.getState().frames[18]!;
    expect(iter2TextFrame.activeIteration).toBe(2);
    expect(iter2TextFrame.currentArtifactId).toBe("art-pa-text-002");
    const iter2Record = iter2TextFrame.artifactsById["art-pa-text-002"];
    expect(iter2Record?.envelope.iteration).toBe(2);
    expect(iter2Record?.envelope.frame_index).toBe(18);
    expect(iter2Record?.envelope.business_caption).toContain("Detected PCP vs PT contradiction");
    expect(
      (iter2Record?.artifact as TextProvenanceArtifact).deterministic_rule_eval?.computed_value,
    ).toBe(21);
  });
});
