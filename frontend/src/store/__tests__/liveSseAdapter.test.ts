import { cleanup, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ArtifactStage } from "../../components/chrome/ArtifactStage";
import type {
  GlassboxAgUiEvent,
  GlassboxMetadata,
  HitlDecisionArtifact,
} from "../../contracts/generated";
import {
  LiveSseAdapter,
  type EventSourceLike,
  type LiveConnectionStatus,
} from "../liveSseAdapter";
import { createInitialReducerState, type TraceManifest } from "../replayAdapter";
import {
  setLiveEventSourceFactoryForTests,
  useGlassboxStore,
} from "../useGlassboxStore";

class FakeEventSource implements EventSourceLike {
  public readonly url: string;
  public readyState = 0; // CONNECTING
  public closed = false;
  public closeCalls = 0;
  public onopen: ((event: Event) => void) | null = null;
  public onmessage: ((event: MessageEvent<string>) => void) | null = null;
  public onerror: ((event: Event) => void) | null = null;

  constructor(url: string) {
    this.url = url;
  }

  public emitOpen(): void {
    this.readyState = 1; // OPEN
    this.onopen?.(new Event("open"));
  }

  public emitMessage(payload: unknown, lastEventId = ""): void {
    const data = typeof payload === "string" ? payload : JSON.stringify(payload);
    this.onmessage?.(
      new MessageEvent<string>("message", {
        data,
        lastEventId,
      }),
    );
  }

  public emitError(readyState = 0): void {
    this.readyState = readyState;
    this.onerror?.(new Event("error"));
  }

  public close(): void {
    this.closed = true;
    this.readyState = 2; // CLOSED
    this.closeCalls += 1;
  }
}

function makeMetadata(
  nodeId: string,
  stage: GlassboxMetadata["stage"] = "agent",
  iteration = 1,
): GlassboxMetadata {
  return {
    schema_version: "glassbox.v1.1",
    repo_id: "databricks-hls-prior-auth-agent",
    node_id: nodeId,
    stage,
    iteration,
    emitted_at: "2026-12-24T00:10:00Z",
    lineage_keys: { patient_id: "syn-p-00412", request_id: "pa-req-00412" },
    lens_hint: "business",
    access_context: {
      auth_mode: "local_synthetic",
      principal_label: "clinical_reviewer_demo",
      has_token_present: true,
      fail_closed_enforced: true,
    },
  };
}

function makeHitlEvent(
  resolution: HitlDecisionArtifact["resolution"],
  emittedAt: string,
): GlassboxAgUiEvent {
  const artifact: HitlDecisionArtifact = {
    artifact_type: "hitl_decision",
    display_meta: { badge_color: "amber", patient_id: "syn-p-00412" },
    gate_title: "Prior Authorization Clinical Review Gate — Lumbar MRI (CPT 72148)",
    subject_id: "syn-p-00412",
    disposition: "ESCALATE_HUMAN",
    autonomous_denial_blocked: true,
    reason_code: "POLICY_CONFLICT_CONSERVATIVE_THERAPY_DURATION",
    rationale_summary:
      "PCP note cites 6 weeks PT while attendance log confirms 21 elapsed days.",
    evidence_refs: ["art-pa-text-002", "doc-pt-00412"],
    available_actions: [
      "APPROVE",
      "REQUEST_MORE_INFO",
      "ESCALATE_CLINICAL_DIRECTOR",
      "HUMAN_DENY_WITH_RATIONALE",
    ],
    resolution,
  };

  return {
    type: "CUSTOM",
    name: "glassbox.artifact.emitted",
    timestamp: Date.parse(emittedAt),
    metadata: {
      glassbox: {
        ...makeMetadata("hitl_escalation_gate", "hitl", 2),
        emitted_at: emittedAt,
      },
    },
    value: {
      event_name: "glassbox.artifact.emitted",
      artifact_id: "art-pa-hitl-004",
      artifact_type: "hitl_decision",
      role: "output",
      business_caption: resolution
        ? `HITL gate resolved: ${resolution.action}`
        : "HITL gate paused awaiting clinician disposition.",
      dev_notes: resolution ? "Resolved via live HITL resume." : "Paused at interrupt.",
      payload: artifact,
    },
  };
}

function makeRunEvent(type: "RUN_STARTED" | "RUN_FINISHED" | "RUN_ERROR", nodeId: string): GlassboxAgUiEvent {
  return {
    type,
    ...(type === "RUN_ERROR" ? { message: "Synthetic runner encountered terminal error." } : {}),
    metadata: {
      glassbox: makeMetadata(nodeId, type === "RUN_STARTED" ? "origin" : "serving", 1),
    },
  };
}

function resetStore(): void {
  useGlassboxStore.getState().disconnectLiveRun();
  setLiveEventSourceFactoryForTests(undefined);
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
    sessionMode: "replay",
    liveApiBase: null,
    liveRunId: null,
    liveStatus: "idle",
    liveError: null,
    followLive: true,
    canStartLiveRun: false,
    availableLiveCases: [],
    selectedLiveCase: "conflicting_pcp_specialist",
    pendingHitlArtifactId: null,
    hitlSubmitting: false,
    hitlError: null,
  });
}

afterEach(() => {
  cleanup();
  resetStore();
  vi.restoreAllMocks();
});

describe("LiveSseAdapter", () => {
  it("deduplicates Last-Event-ID sequences, tracks reconnecting transitions, and closes EventSource immediately on RUN_FINISHED", () => {
    const sources: FakeEventSource[] = [];
    const receivedEvents: GlassboxAgUiEvent[] = [];
    const statuses: LiveConnectionStatus[] = [];
    const errors: string[] = [];

    const adapter = new LiveSseAdapter(
      {
        onEvent: (event) => receivedEvents.push(event),
        onStatusChange: (status) => statuses.push(status),
        onError: (msg) => errors.push(msg),
      },
      (url) => {
        const es = new FakeEventSource(url);
        sources.push(es);
        return es;
      },
    );

    adapter.connect("/api/glassbox/runs/run-001/events");
    expect(sources).toHaveLength(1);
    const es = sources[0]!;
    expect(es.url).toBe("/api/glassbox/runs/run-001/events");
    expect(statuses).toEqual(["connecting"]);

    es.emitOpen();
    expect(statuses).toEqual(["connecting", "live"]);

    // Seq 1 accepted
    es.emitMessage(makeRunEvent("RUN_STARTED", "origin_synthea"), "1");
    expect(receivedEvents).toHaveLength(1);
    expect(adapter.getLastSeenSeq()).toBe(1);

    // Transient disconnect -> reconnecting -> reconnect -> live
    es.emitError(0);
    expect(statuses[statuses.length - 1]).toBe("reconnecting");
    es.emitOpen();
    expect(statuses[statuses.length - 1]).toBe("live");

    // Duplicate seq 1 and stale seq 0 ignored after reconnect
    es.emitMessage(makeRunEvent("RUN_STARTED", "origin_synthea"), "1");
    es.emitMessage(makeRunEvent("RUN_STARTED", "origin_synthea"), "0");
    expect(receivedEvents).toHaveLength(1);

    // Malformed JSON triggers onError without crashing; non-glassbox JSON ignored
    es.emitMessage("{not-valid-json", "2");
    expect(errors).toHaveLength(1);
    es.emitMessage({ type: "CUSTOM", name: "other" }, "3");
    expect(receivedEvents).toHaveLength(1);

    // Terminal RUN_FINISHED immediately closes EventSource so no reconnect loop occurs
    es.emitMessage(makeRunEvent("RUN_FINISHED", "gold_serving"), "4");
    expect(receivedEvents).toHaveLength(2);
    expect(es.closed).toBe(true);
    expect(es.closeCalls).toBe(1);
    expect(statuses[statuses.length - 1]).toBe("completed");

    // Subsequent browser error event after EOF close is strictly ignored
    es.emitError(0);
    expect(statuses[statuses.length - 1]).toBe("completed");
  });

  it("closes EventSource immediately on RUN_ERROR and reports error when EventSource closes unexpectedly", () => {
    const sources: FakeEventSource[] = [];
    const statuses: LiveConnectionStatus[] = [];
    const errors: string[] = [];

    const adapter = new LiveSseAdapter(
      {
        onEvent: () => undefined,
        onStatusChange: (status) => statuses.push(status),
        onError: (msg) => errors.push(msg),
      },
      (url) => {
        const es = new FakeEventSource(url);
        sources.push(es);
        return es;
      },
    );

    adapter.connect("/api/glassbox/runs/run-err/events");
    const firstEs = sources[0]!;
    firstEs.emitOpen();
    firstEs.emitMessage(makeRunEvent("RUN_ERROR", "langgraph_policy_eval"), "1");

    expect(firstEs.closed).toBe(true);
    expect(statuses[statuses.length - 1]).toBe("error");
    expect(errors[0]).toContain("terminal error");

    // Reconnect and simulate readyState === CLOSED error
    adapter.connect("/api/glassbox/runs/run-closed/events");
    const secondEs = sources[1]!;
    secondEs.emitOpen();
    secondEs.emitError(2); // EventSource.CLOSED
    expect(secondEs.closed).toBe(true);
    expect(statuses[statuses.length - 1]).toBe("error");
  });
});

describe("useGlassboxStore live SSE & Surgical Lock #3", () => {
  it("preserves historical unresolved HITL frame immutably when same artifact_id resolves over SSE and disengages Follow Live on backward scrub", async () => {
    const sources: FakeEventSource[] = [];
    setLiveEventSourceFactoryForTests((url) => {
      const es = new FakeEventSource(url);
      sources.push(es);
      return es;
    });

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "./traces/manifest.json") {
        const liveManifest: TraceManifest = {
          schema_version: "glassbox.v1.1",
          generated_at: "2026-12-24T00:00:00Z",
          mode: "live",
          default_trace_id: "",
          telemetry_base_uris: {
            mlflow_uri: "http://127.0.0.1:5050",
            phoenix_uri: "http://127.0.0.1:6007",
          },
          traces: [],
          live: {
            api_base: "/api/glassbox",
            active_run_id: "run-lock3",
            can_start_run: true,
            available_cases: ["conflicting_pcp_specialist"],
          },
        };
        return new Response(JSON.stringify(liveManifest), { status: 200 });
      }
      if (url === "/api/glassbox/runs/run-lock3/resume") {
        return new Response(
          JSON.stringify({
            run_id: "run-lock3",
            status: "resumed",
            artifact_id: "art-pa-hitl-004",
            redacted: false,
            resolution: {
              action: "REQUEST_MORE_INFO",
              resolved_by: "dr_synthetic_md_01",
              resolved_at: "2026-12-24T00:12:00Z",
              rationale: "Request verified PT attendance sheet covering 42 days.",
            },
          }),
          { status: 200 },
        );
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    await useGlassboxStore.getState().loadManifest();

    expect(useGlassboxStore.getState().sessionMode).toBe("live");
    expect(useGlassboxStore.getState().liveRunId).toBe("run-lock3");
    expect(sources).toHaveLength(1);
    const es = sources[0]!;
    es.emitOpen();
    expect(useGlassboxStore.getState().liveStatus).toBe("live");

    // Frame 0: RUN_STARTED
    es.emitMessage(makeRunEvent("RUN_STARTED", "origin_synthea"), "1");
    // Frame 1 (frame N): Unresolved HITL decision artifact (resolution = null)
    es.emitMessage(makeHitlEvent(null, "2026-12-24T00:11:00Z"), "2");

    expect(useGlassboxStore.getState().frames).toHaveLength(2);
    expect(useGlassboxStore.getState().stepIndex).toBe(1);
    expect(useGlassboxStore.getState().pendingHitlArtifactId).toBe("art-pa-hitl-004");
    expect(useGlassboxStore.getState().liveStatus).toBe("paused_hitl");

    // Submit clinician decision -> locks buttons until resolved artifact arrives on SSE
    await useGlassboxStore
      .getState()
      .submitHitlDecision(
        "REQUEST_MORE_INFO",
        "Request verified PT attendance sheet covering 42 days.",
        "art-pa-hitl-004",
      );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/glassbox/runs/run-lock3/resume",
      expect.objectContaining({ method: "POST" }),
    );
    expect(useGlassboxStore.getState().hitlSubmitting).toBe(true);
    expect(useGlassboxStore.getState().liveStatus).toBe("resuming");

    // Frame 2 (frame M): Resolved HITL artifact with the SAME artifact_id arrives via SSE
    es.emitMessage(
      makeHitlEvent(
        {
          action: "REQUEST_MORE_INFO",
          resolved_by: "dr_synthetic_md_01",
          resolved_at: "2026-12-24T00:12:00Z",
          rationale: "Request verified PT attendance sheet covering 42 days.",
        },
        "2026-12-24T00:12:00Z",
      ),
      "3",
    );

    const afterResolve = useGlassboxStore.getState();
    expect(afterResolve.frames).toHaveLength(3);
    expect(afterResolve.stepIndex).toBe(2);
    expect(afterResolve.pendingHitlArtifactId).toBeNull();
    expect(afterResolve.hitlSubmitting).toBe(false);
    expect(afterResolve.liveStatus).toBe("live");
    expect(afterResolve.followLive).toBe(true);

    // Live tail (frame M = 2) holds resolution !== null
    const tailRecord = afterResolve.frames[2]?.artifactsById["art-pa-hitl-004"];
    expect(tailRecord?.artifact.artifact_type).toBe("hitl_decision");
    expect((tailRecord?.artifact as HitlDecisionArtifact).resolution?.action).toBe(
      "REQUEST_MORE_INFO",
    );

    // Render ArtifactStage at live tail -> displays hitl-resolution-card
    const { rerender } = render(createElement(ArtifactStage));
    expect(screen.getByTestId("hitl-resolution-card")).toBeInTheDocument();
    expect(screen.getByTestId("hitl-resolution-card")).toHaveTextContent(
      "dr_synthetic_md_01",
    );

    // Scrub backward to frame N = 1 -> MUST disengage Follow Live & preserve unresolved snapshot!
    useGlassboxStore.getState().setStep(1);
    const scrubbed = useGlassboxStore.getState();
    expect(scrubbed.stepIndex).toBe(1);
    expect(scrubbed.followLive).toBe(false);

    const historicalRecord = scrubbed.frames[1]?.artifactsById["art-pa-hitl-004"];
    expect((historicalRecord?.artifact as HitlDecisionArtifact).resolution).toBeNull();

    // Historical frame N renders unresolved read-only view (never re-opens resolved live gate!)
    rerender(createElement(ArtifactStage));
    expect(screen.queryByTestId("hitl-resolution-card")).not.toBeInTheDocument();
    expect(screen.getByTestId("hitl-readonly-badge")).toBeInTheDocument();
    expect(screen.getByTestId("hitl-action-APPROVE")).toBeDisabled();

    // While followLive is false, incoming RUN_FINISHED does NOT yank user off frame 1
    es.emitMessage(makeRunEvent("RUN_FINISHED", "gold_serving"), "4");
    expect(useGlassboxStore.getState().frames).toHaveLength(4);
    expect(useGlassboxStore.getState().stepIndex).toBe(1);
    expect(useGlassboxStore.getState().liveStatus).toBe("completed");
    expect(es.closed).toBe(true);
  });

  it("handles 422 validation errors by re-enabling HITL retry and handles 409 conflicts by clearing stale gate", async () => {
    const sources: FakeEventSource[] = [];
    setLiveEventSourceFactoryForTests((url) => {
      const es = new FakeEventSource(url);
      sources.push(es);
      return es;
    });

    let resumeStatus = 422;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      if (resumeStatus === 422) {
        return new Response(
          JSON.stringify({
            detail: [{ msg: "operator_note is required for HUMAN_DENY_WITH_RATIONALE" }],
          }),
          { status: 422 },
        );
      }
      return new Response(
        JSON.stringify({ detail: "HITL gate already resolved for this run." }),
        { status: 409 },
      );
    });

    useGlassboxStore.getState().connectLiveRun("run-errors");
    sources[0]!.emitOpen();
    sources[0]!.emitMessage(makeHitlEvent(null, "2026-12-24T00:11:00Z"), "1");

    // 422 validation error -> re-enables buttons at paused_hitl
    await useGlassboxStore
      .getState()
      .submitHitlDecision("HUMAN_DENY_WITH_RATIONALE", "", "art-pa-hitl-004");
    expect(useGlassboxStore.getState().hitlSubmitting).toBe(false);
    expect(useGlassboxStore.getState().liveStatus).toBe("paused_hitl");
    expect(useGlassboxStore.getState().pendingHitlArtifactId).toBe("art-pa-hitl-004");
    expect(useGlassboxStore.getState().hitlError).toContain("operator_note is required");

    // 409 conflict -> clears stale pending gate without crashing
    resumeStatus = 409;
    await useGlassboxStore
      .getState()
      .submitHitlDecision("APPROVE", "Approved.", "art-pa-hitl-004");
    expect(useGlassboxStore.getState().hitlSubmitting).toBe(false);
    expect(useGlassboxStore.getState().pendingHitlArtifactId).toBeNull();
    expect(useGlassboxStore.getState().hitlError).toContain("already resolved");
  });

  it("starts a live run via POST /runs and opens SSE connection on events_url", async () => {
    const sources: FakeEventSource[] = [];
    setLiveEventSourceFactoryForTests((url) => {
      const es = new FakeEventSource(url);
      sources.push(es);
      return es;
    });

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "./traces/manifest.json") {
        const liveManifest: TraceManifest = {
          schema_version: "glassbox.v1.1",
          generated_at: "2026-12-24T00:00:00Z",
          mode: "live",
          default_trace_id: "",
          telemetry_base_uris: {
            mlflow_uri: "http://127.0.0.1:5050",
            phoenix_uri: "http://127.0.0.1:6007",
          },
          traces: [],
          live: {
            api_base: "/api/glassbox",
            active_run_id: null,
            can_start_run: true,
            available_cases: ["conflicting_pcp_specialist", "clean_approval"],
          },
        };
        return new Response(JSON.stringify(liveManifest), { status: 200 });
      }
      if (url === "/api/glassbox/runs") {
        return new Response(
          JSON.stringify({
            run_id: "run-new-42",
            thread_id: "thread-42",
            status: "running",
            events_url: "/api/glassbox/runs/run-new-42/events",
            resume_url: "/api/glassbox/runs/run-new-42/resume",
          }),
          { status: 201 },
        );
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    await useGlassboxStore.getState().loadManifest();
    expect(useGlassboxStore.getState().liveStatus).toBe("idle");
    expect(useGlassboxStore.getState().canStartLiveRun).toBe(true);
    expect(sources).toHaveLength(0);

    await useGlassboxStore.getState().startLiveRun("conflicting_pcp_specialist");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/glassbox/runs",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ mode: "runner", case_id: "conflicting_pcp_specialist" }),
      }),
    );
    expect(useGlassboxStore.getState().liveRunId).toBe("run-new-42");
    expect(sources).toHaveLength(1);
    expect(sources[0]?.url).toBe("/api/glassbox/runs/run-new-42/events");
  });

  it("issues ZERO /api/* requests in Replay and Export modes (zero-server GitHub Pages invariant)", async () => {
    const eventSourceSpy = vi.fn();
    setLiveEventSourceFactoryForTests((url) => {
      eventSourceSpy(url);
      return new FakeEventSource(url);
    });

    const requestedUrls: string[] = [];
    const sampleNdjson = `${JSON.stringify(makeRunEvent("RUN_STARTED", "origin_synthea"))}\n`;

    for (const mode of ["replay", "export"] as const) {
      resetStore();
      setLiveEventSourceFactoryForTests((url) => {
        eventSourceSpy(url);
        return new FakeEventSource(url);
      });
      requestedUrls.length = 0;

      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = typeof input === "string" ? input : input.toString();
        requestedUrls.push(url);
        if (url === "./traces/manifest.json") {
          const manifest: TraceManifest = {
            schema_version: "glassbox.v1.1",
            generated_at: "2026-12-24T00:00:00Z",
            mode,
            default_trace_id: "prior_auth_golden",
            telemetry_base_uris: {
              mlflow_uri: "http://127.0.0.1:5050",
              phoenix_uri: "http://127.0.0.1:6007",
            },
            traces: [
              {
                id: "prior_auth_golden",
                file: "prior_auth_golden.gbx.ndjson",
                title: "Prior Auth Golden",
                repo_id: "databricks-hls-prior-auth-agent",
                topology_id: "prior-auth-v1",
                pipeline_mode: "agentic",
                event_count: 1,
                byte_size: sampleNdjson.length,
                sha256: "0".repeat(64),
                is_synthetic_verified: true,
                zero_phi_badge: "100% SYNTHETIC — ZERO PHI",
                artifact_types_present: [],
                lineage_keys: {},
              },
            ],
          };
          return new Response(JSON.stringify(manifest), { status: 200 });
        }
        if (url === "./traces/prior_auth_golden.gbx.ndjson") {
          return new Response(sampleNdjson, { status: 200 });
        }
        throw new Error(`Unexpected fetch in ${mode} mode: ${url}`);
      });

      await useGlassboxStore.getState().loadManifest();

      expect(useGlassboxStore.getState().sessionMode).toBe(mode);
      expect(requestedUrls).toEqual([
        "./traces/manifest.json",
        "./traces/prior_auth_golden.gbx.ndjson",
      ]);
      expect(requestedUrls.some((u) => u.includes("/api/"))).toBe(false);
      expect(eventSourceSpy).not.toHaveBeenCalled();
    }
  });
});
