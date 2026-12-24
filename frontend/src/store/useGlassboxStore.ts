import { create } from "zustand";
import type { LensMode } from "../components/artifacts/types";
import type { GlassboxAgUiEvent, HitlAction } from "../contracts/generated";
import { isArtifactEmittedPayload } from "./eventGuards";
import {
  buildLiveEventsUrl,
  LiveApiError,
  LiveSseAdapter,
  startLiveRunRequest,
  submitHitlResumeRequest,
  type EventSourceFactory,
  type LiveConnectionStatus,
  type SessionMode,
} from "./liveSseAdapter";
import {
  createInitialReducerState,
  parseNdjsonTrace,
  reduceEventsToFrames,
  reduceNextEvent,
  type ReplayReducerState,
  type TimelineFrame,
  type TraceManifest,
} from "./replayAdapter";

export interface InitialLoadOptions {
  readonly traceId?: string | null;
  readonly runId?: string | null;
  readonly step?: number | null;
  readonly lens?: LensMode | null;
  readonly lineageKey?: string | null;
}

export interface GlassboxStoreState {
  readonly manifest: TraceManifest | null;
  readonly manifestLoading: boolean;
  readonly manifestError: string | null;
  readonly traceLoading: boolean;
  readonly traceError: string | null;
  readonly activeTraceId: string | null;
  readonly frames: readonly TimelineFrame[];
  readonly reducerState: ReplayReducerState;
  readonly stepIndex: number;
  readonly lens: LensMode;
  readonly railExpanded: boolean;
  readonly railLocked: boolean;
  readonly activeLineageKey: string | null;
  readonly focusedDocId: string | null;
  readonly isPlaying: boolean;

  readonly sessionMode: SessionMode;
  readonly liveApiBase: string | null;
  readonly liveRunId: string | null;
  readonly liveStatus: LiveConnectionStatus;
  readonly liveError: string | null;
  readonly followLive: boolean;
  readonly canStartLiveRun: boolean;
  readonly availableLiveCases: readonly string[];
  readonly selectedLiveCase: string;
  readonly pendingHitlArtifactId: string | null;
  readonly hitlSubmitting: boolean;
  readonly hitlError: string | null;

  readonly loadManifest: (options?: InitialLoadOptions) => Promise<void>;
  readonly selectTrace: (traceId: string, targetStep?: number | null) => Promise<void>;
  readonly setStep: (index: number) => void;
  readonly stepNext: () => void;
  readonly stepPrev: () => void;
  readonly jumpToStage0: () => void;
  readonly jumpToNode: (nodeId: string) => void;
  readonly jumpToNodeIteration: (nodeId: string, iteration: number) => void;
  readonly jumpToArtifact: (artifactId: string) => void;
  readonly jumpToEvidenceRef: (refId: string) => void;
  readonly appendEvent: (event: GlassboxAgUiEvent, followTail?: boolean) => void;
  readonly setLens: (lens: LensMode) => void;
  readonly toggleLens: () => void;
  readonly toggleRailExpanded: () => void;
  readonly toggleRailLocked: () => void;
  readonly setActiveLineageKey: (key: string | null) => void;
  readonly setFocusedDocId: (docId: string | null) => void;
  readonly togglePlay: () => void;
  readonly stopPlay: () => void;
  readonly setFollowLive: (enabled: boolean) => void;
  readonly setSelectedLiveCase: (caseId: string) => void;
  readonly connectLiveRun: (runId: string, eventsUrl?: string) => void;
  readonly disconnectLiveRun: () => void;
  readonly startLiveRun: (caseId?: string) => Promise<void>;
  readonly submitHitlDecision: (
    action: HitlAction,
    operatorNote: string,
    artifactId: string,
  ) => Promise<void>;
}

const DEFAULT_LIVE_CASE = "conflicting_pcp_specialist";

let activeLiveAdapter: LiveSseAdapter | null = null;
let testEventSourceFactory: EventSourceFactory | undefined;

export function setLiveEventSourceFactoryForTests(factory?: EventSourceFactory): void {
  testEventSourceFactory = factory;
}

function closeActiveLiveAdapter(): void {
  if (activeLiveAdapter !== null) {
    activeLiveAdapter.disconnect();
    activeLiveAdapter = null;
  }
}

function clampStep(index: number, total: number): number {
  if (total <= 0) {
    return 0;
  }
  return Math.max(0, Math.min(Math.trunc(index), total - 1));
}

function isValidManifest(value: unknown): value is TraceManifest {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  if (obj.mode === "live") {
    const validTraces = obj.traces === undefined || Array.isArray(obj.traces);
    const validDefault =
      obj.default_trace_id === undefined ||
      obj.default_trace_id === null ||
      typeof obj.default_trace_id === "string";
    return validTraces && validDefault;
  }
  return Array.isArray(obj.traces) && typeof obj.default_trace_id === "string";
}

export const useGlassboxStore = create<GlassboxStoreState>((set, get) => ({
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
  selectedLiveCase: DEFAULT_LIVE_CASE,
  pendingHitlArtifactId: null,
  hitlSubmitting: false,
  hitlError: null,

  loadManifest: async (options?: InitialLoadOptions): Promise<void> => {
    set({
      manifestLoading: true,
      manifestError: null,
      ...(options?.lens ? { lens: options.lens } : {}),
      ...(options?.lineageKey !== undefined ? { activeLineageKey: options.lineageKey } : {}),
    });

    try {
      // Strictly relative path so Vite base './' works at root and subpaths.
      const response = await fetch("./traces/manifest.json", { cache: "no-cache" });
      if (!response.ok) {
        throw new Error(`Manifest fetch failed (${response.status} ${response.statusText}).`);
      }
      const data: unknown = await response.json();
      if (!isValidManifest(data)) {
        throw new Error("Invalid trace manifest schema.");
      }

      if (data.mode === "live") {
        closeActiveLiveAdapter();
        const availableCases = data.live?.available_cases ?? [];
        const normalizedManifest: TraceManifest = {
          ...data,
          traces: Array.isArray(data.traces) ? data.traces : [],
          default_trace_id:
            typeof data.default_trace_id === "string" ? data.default_trace_id : "",
        };

        set({
          manifest: normalizedManifest,
          manifestLoading: false,
          manifestError: null,
          sessionMode: "live",
          liveApiBase: data.live?.api_base ?? "/api/glassbox",
          canStartLiveRun: Boolean(data.live?.can_start_run),
          availableLiveCases: availableCases,
          selectedLiveCase: availableCases[0] ?? DEFAULT_LIVE_CASE,
          followLive: true,
          activeTraceId: null,
          liveRunId: null,
          liveStatus: "idle",
          liveError: null,
          traceLoading: false,
          traceError: null,
          frames: [],
          reducerState: createInitialReducerState(),
          stepIndex: 0,
          pendingHitlArtifactId: null,
          hitlSubmitting: false,
          hitlError: null,
          isPlaying: false,
          focusedDocId: null,
        });

        const targetRunId = options?.runId ?? data.live?.active_run_id ?? null;
        if (targetRunId && targetRunId.trim().length > 0) {
          get().connectLiveRun(targetRunId.trim());
        }
        return;
      }

      closeActiveLiveAdapter();
      const resolvedSessionMode: SessionMode = data.mode === "export" ? "export" : "replay";

      set({
        manifest: data,
        manifestLoading: false,
        manifestError: null,
        sessionMode: resolvedSessionMode,
        liveApiBase: null,
        liveRunId: null,
        liveStatus: "idle",
        liveError: null,
        canStartLiveRun: false,
        availableLiveCases: [],
        pendingHitlArtifactId: null,
        hitlSubmitting: false,
        hitlError: null,
      });

      const requestedTrace =
        options?.traceId && data.traces.some((entry) => entry.id === options.traceId)
          ? options.traceId
          : null;
      const fallbackTrace = data.traces.some((entry) => entry.id === data.default_trace_id)
        ? data.default_trace_id
        : (data.traces[0]?.id ?? null);
      const chosenTraceId = requestedTrace ?? fallbackTrace;

      if (chosenTraceId) {
        await get().selectTrace(chosenTraceId, options?.step ?? null);
      }
    } catch (err) {
      set({
        manifestLoading: false,
        manifestError: err instanceof Error ? err.message : "Failed to load trace manifest.",
      });
    }
  },

  selectTrace: async (traceId: string, targetStep?: number | null): Promise<void> => {
    const { manifest, activeLineageKey } = get();
    if (!manifest) {
      return;
    }
    const entry = manifest.traces.find((item) => item.id === traceId);
    if (!entry) {
      set({ traceError: `Trace "${traceId}" was not found in manifest.` });
      return;
    }

    closeActiveLiveAdapter();
    set({
      traceLoading: true,
      traceError: null,
      isPlaying: false,
      focusedDocId: null,
    });

    try {
      // Strictly relative path under ./traces/
      const response = await fetch(`./traces/${entry.file}`, { cache: "no-cache" });
      if (!response.ok) {
        throw new Error(`Trace fetch failed (${response.status} ${response.statusText}).`);
      }
      const rawText = await response.text();
      const events = parseNdjsonTrace(rawText);
      const reducerState = reduceEventsToFrames(events);
      const total = reducerState.frames.length;

      const defaultLanding = reducerState.stage0ArtifactFrameIndex ?? 0;
      const nextStep =
        typeof targetStep === "number" && Number.isFinite(targetStep)
          ? clampStep(targetStep, total)
          : clampStep(defaultLanding, total);

      const nextLineageKey =
        activeLineageKey && Object.prototype.hasOwnProperty.call(reducerState.lineageKeys, activeLineageKey)
          ? activeLineageKey
          : null;

      set({
        activeTraceId: entry.id,
        frames: reducerState.frames,
        reducerState,
        stepIndex: nextStep,
        activeLineageKey: nextLineageKey,
        traceLoading: false,
        traceError: null,
        focusedDocId: null,
        isPlaying: false,
      });
    } catch (err) {
      set({
        traceLoading: false,
        traceError: err instanceof Error ? err.message : "Failed to load trace bundle.",
      });
    }
  },

  setStep: (index: number): void => {
    const { frames, sessionMode } = get();
    const clamped = clampStep(index, frames.length);
    set({
      stepIndex: clamped,
      focusedDocId: null,
      ...(sessionMode === "live"
        ? { followLive: frames.length > 0 && clamped === frames.length - 1 }
        : {}),
    });
  },

  stepNext: (): void => {
    const { stepIndex, frames, isPlaying, sessionMode } = get();
    if (frames.length === 0) {
      return;
    }
    if (stepIndex >= frames.length - 1) {
      if (isPlaying) {
        set({ isPlaying: false });
      }
      return;
    }
    const nextStep = stepIndex + 1;
    set({
      stepIndex: nextStep,
      focusedDocId: null,
      ...(sessionMode === "live" && nextStep === frames.length - 1 ? { followLive: true } : {}),
    });
  },

  stepPrev: (): void => {
    const { stepIndex, sessionMode } = get();
    if (stepIndex <= 0) {
      set({
        isPlaying: false,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
      return;
    }
    set({
      stepIndex: stepIndex - 1,
      isPlaying: false,
      focusedDocId: null,
      ...(sessionMode === "live" ? { followLive: false } : {}),
    });
  },

  jumpToStage0: (): void => {
    const { reducerState, frames, sessionMode } = get();
    const target = reducerState.stage0ArtifactFrameIndex ?? 0;
    set({
      stepIndex: clampStep(target, frames.length),
      isPlaying: false,
      focusedDocId: null,
      ...(sessionMode === "live" ? { followLive: false } : {}),
    });
  },

  jumpToNode: (nodeId: string): void => {
    const { reducerState, frames, sessionMode } = get();
    const nodeSnap = reducerState.nodes[nodeId];
    if (!nodeSnap || frames.length === 0) {
      return;
    }

    // Prefer latest artifact frame on this node, then latest guardrail frame, then last frame.
    const latestIterArtifactFrames =
      nodeSnap.artifactFramesByIteration[nodeSnap.latestIteration] ?? [];
    let preferredArtifactFrame: number | undefined =
      latestIterArtifactFrames[latestIterArtifactFrames.length - 1];

    if (preferredArtifactFrame === undefined) {
      for (let i = nodeSnap.iterations.length - 1; i >= 0; i -= 1) {
        const iter = nodeSnap.iterations[i];
        if (iter === undefined) {
          continue;
        }
        const iterFrames = nodeSnap.artifactFramesByIteration[iter] ?? [];
        const candidate = iterFrames[iterFrames.length - 1];
        if (typeof candidate === "number") {
          preferredArtifactFrame = candidate;
          break;
        }
      }
    }

    if (typeof preferredArtifactFrame === "number") {
      set({
        stepIndex: clampStep(preferredArtifactFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
      return;
    }

    if (nodeSnap.lastGuardrailFrameIndex !== null) {
      set({
        stepIndex: clampStep(nodeSnap.lastGuardrailFrameIndex, frames.length),
        isPlaying: false,
        focusedDocId: null,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
      return;
    }

    const fallbackFrame = nodeSnap.lastFrameByIteration[nodeSnap.latestIteration];
    if (typeof fallbackFrame === "number") {
      set({
        stepIndex: clampStep(fallbackFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
    }
  },

  jumpToNodeIteration: (nodeId: string, iteration: number): void => {
    const { reducerState, frames, sessionMode } = get();
    const nodeSnap = reducerState.nodes[nodeId];
    if (!nodeSnap || frames.length === 0) {
      return;
    }

    const iterArtifactFrames = nodeSnap.artifactFramesByIteration[iteration] ?? [];
    const latestIterArtifactFrame = iterArtifactFrames[iterArtifactFrames.length - 1];
    if (typeof latestIterArtifactFrame === "number") {
      set({
        stepIndex: clampStep(latestIterArtifactFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
      return;
    }

    const iterFrame = nodeSnap.lastFrameByIteration[iteration];
    if (typeof iterFrame === "number") {
      set({
        stepIndex: clampStep(iterFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
        ...(sessionMode === "live" ? { followLive: false } : {}),
      });
    }
  },

  jumpToArtifact: (artifactId: string): void => {
    const { reducerState, frames, sessionMode } = get();
    const record = reducerState.artifactsById[artifactId];
    if (!record || frames.length === 0) {
      return;
    }
    set({
      stepIndex: clampStep(record.envelope.frame_index, frames.length),
      isPlaying: false,
      focusedDocId: null,
      ...(sessionMode === "live" ? { followLive: false } : {}),
    });
  },

  jumpToEvidenceRef: (refId: string): void => {
    const { reducerState, frames, sessionMode } = get();
    const target = reducerState.evidenceIndex[refId];
    if (!target || frames.length === 0) {
      return;
    }
    set({
      stepIndex: clampStep(target.frameIndex, frames.length),
      isPlaying: false,
      focusedDocId: target.docId ?? null,
      ...(sessionMode === "live" ? { followLive: false } : {}),
    });
  },

  appendEvent: (event: GlassboxAgUiEvent, followTail?: boolean): void => {
    const {
      reducerState,
      stepIndex,
      frames,
      sessionMode,
      followLive,
      liveStatus,
      liveError,
      pendingHitlArtifactId,
      hitlSubmitting,
      hitlError,
    } = get();

    const wasAtTail = frames.length === 0 || stepIndex === frames.length - 1;
    const nextState = reduceNextEvent(reducerState, event);
    const nextFrames = nextState.frames;

    const effectiveFollow =
      sessionMode === "live"
        ? (followTail ?? followLive)
        : (followTail ?? true) && wasAtTail;
    const nextStep =
      effectiveFollow && nextFrames.length > 0 ? nextFrames.length - 1 : stepIndex;

    let nextLiveStatus = liveStatus;
    let nextLiveError = liveError;
    let nextPendingHitlArtifactId = pendingHitlArtifactId;
    let nextHitlSubmitting = hitlSubmitting;
    let nextHitlError = hitlError;

    if (sessionMode === "live") {
      if (
        event.type === "CUSTOM" &&
        event.name === "glassbox.artifact.emitted" &&
        isArtifactEmittedPayload(event.value) &&
        event.value.payload.artifact_type === "hitl_decision"
      ) {
        if (!event.value.payload.resolution) {
          nextPendingHitlArtifactId = event.value.artifact_id;
          nextLiveStatus = "paused_hitl";
          nextHitlSubmitting = false;
          nextHitlError = null;
        } else {
          nextPendingHitlArtifactId = null;
          nextHitlSubmitting = false;
          nextHitlError = null;
          nextLiveStatus = "live";
        }
      } else if (event.type === "RUN_FINISHED") {
        nextLiveStatus = "completed";
        nextPendingHitlArtifactId = null;
        nextHitlSubmitting = false;
      } else if (event.type === "RUN_ERROR") {
        nextLiveStatus = "error";
        nextPendingHitlArtifactId = null;
        nextHitlSubmitting = false;
        if (typeof event.message === "string" && event.message.trim().length > 0) {
          nextLiveError = event.message;
        }
      }
    }

    set({
      reducerState: nextState,
      frames: nextFrames,
      stepIndex: clampStep(nextStep, nextFrames.length),
      liveStatus: nextLiveStatus,
      liveError: nextLiveError,
      pendingHitlArtifactId: nextPendingHitlArtifactId,
      hitlSubmitting: nextHitlSubmitting,
      hitlError: nextHitlError,
    });
  },

  setLens: (lens: LensMode): void => {
    set({ lens });
  },

  toggleLens: (): void => {
    const { lens } = get();
    set({ lens: lens === "customer" ? "developer" : "customer" });
  },

  toggleRailExpanded: (): void => {
    set((state) => ({ railExpanded: !state.railExpanded }));
  },

  toggleRailLocked: (): void => {
    set((state) => ({ railLocked: !state.railLocked }));
  },

  setActiveLineageKey: (key: string | null): void => {
    set({ activeLineageKey: key && key.length > 0 ? key : null });
  },

  setFocusedDocId: (docId: string | null): void => {
    set({ focusedDocId: docId });
  },

  togglePlay: (): void => {
    const { isPlaying, stepIndex, frames, sessionMode } = get();
    if (frames.length === 0) {
      return;
    }
    if (isPlaying) {
      set({ isPlaying: false });
      return;
    }
    // Restart from frame 0 if already at end of trace.
    const nextStep = stepIndex >= frames.length - 1 ? 0 : stepIndex;
    set({
      isPlaying: true,
      stepIndex: nextStep,
      focusedDocId: null,
      ...(sessionMode === "live" ? { followLive: false } : {}),
    });
  },

  stopPlay: (): void => {
    set({ isPlaying: false });
  },

  setFollowLive: (enabled: boolean): void => {
    const { frames } = get();
    if (enabled) {
      set({
        followLive: true,
        isPlaying: false,
        focusedDocId: null,
        ...(frames.length > 0 ? { stepIndex: frames.length - 1 } : {}),
      });
      return;
    }
    set({ followLive: false });
  },

  setSelectedLiveCase: (caseId: string): void => {
    set({ selectedLiveCase: caseId });
  },

  connectLiveRun: (runId: string, eventsUrl?: string): void => {
    closeActiveLiveAdapter();
    const apiBase = get().liveApiBase ?? "/api/glassbox";
    const resolvedUrl = eventsUrl ?? buildLiveEventsUrl(apiBase, runId);

    set({
      sessionMode: "live",
      liveApiBase: apiBase,
      liveRunId: runId,
      liveStatus: "connecting",
      liveError: null,
      traceLoading: false,
      traceError: null,
      frames: [],
      reducerState: createInitialReducerState(),
      stepIndex: 0,
      followLive: true,
      isPlaying: false,
      focusedDocId: null,
      pendingHitlArtifactId: null,
      hitlSubmitting: false,
      hitlError: null,
    });

    const adapter = new LiveSseAdapter(
      {
        onEvent: (event) => {
          if (activeLiveAdapter !== adapter) {
            return;
          }
          get().appendEvent(event);
        },
        onStatusChange: (status) => {
          if (activeLiveAdapter !== adapter) {
            return;
          }
          const current = get();
          if (status === "live" && current.pendingHitlArtifactId !== null) {
            set({
              liveStatus: current.hitlSubmitting ? "resuming" : "paused_hitl",
              liveError: null,
            });
            return;
          }
          set({
            liveStatus: status,
            ...(status === "live" || status === "completed" ? { liveError: null } : {}),
          });
        },
        onError: (message) => {
          if (activeLiveAdapter !== adapter) {
            return;
          }
          set({ liveError: message });
        },
      },
      testEventSourceFactory,
    );

    activeLiveAdapter = adapter;
    adapter.connect(resolvedUrl);
  },

  disconnectLiveRun: (): void => {
    closeActiveLiveAdapter();
  },

  startLiveRun: async (caseId?: string): Promise<void> => {
    const { sessionMode, liveApiBase, selectedLiveCase } = get();
    if (sessionMode !== "live") {
      return;
    }
    const apiBase = liveApiBase ?? "/api/glassbox";
    const chosenCase = caseId ?? selectedLiveCase;

    set({
      liveStatus: "connecting",
      liveError: null,
      traceError: null,
    });

    try {
      const started = await startLiveRunRequest(apiBase, { caseId: chosenCase });
      get().connectLiveRun(started.run_id, started.events_url);
    } catch (err) {
      const detail =
        err instanceof LiveApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "Failed to start live run.";
      set({
        liveStatus: "error",
        liveError: detail,
      });
    }
  },

  submitHitlDecision: async (
    action: HitlAction,
    operatorNote: string,
    artifactId: string,
  ): Promise<void> => {
    const { sessionMode, liveApiBase, liveRunId, pendingHitlArtifactId, hitlSubmitting } =
      get();
    if (
      sessionMode !== "live" ||
      !liveRunId ||
      pendingHitlArtifactId !== artifactId ||
      hitlSubmitting
    ) {
      return;
    }

    const apiBase = liveApiBase ?? "/api/glassbox";
    set({
      hitlSubmitting: true,
      hitlError: null,
      liveStatus: "resuming",
    });

    try {
      await submitHitlResumeRequest(apiBase, liveRunId, {
        action,
        operator_note: operatorNote,
        artifact_id: artifactId,
      });
      // Keep buttons locked (hitlSubmitting: true) until the resolved HitlDecisionArtifact
      // arrives over SSE and clears pendingHitlArtifactId + hitlSubmitting.
    } catch (err) {
      if (err instanceof LiveApiError && err.status === 409) {
        const currentStatus = get().liveStatus;
        set({
          hitlSubmitting: false,
          pendingHitlArtifactId: null,
          hitlError: err.detail,
          liveStatus: currentStatus === "resuming" ? "live" : currentStatus,
        });
        return;
      }

      const detail =
        err instanceof LiveApiError
          ? err.detail
          : err instanceof Error
            ? err.message
            : "Failed to submit HITL disposition.";
      set({
        hitlSubmitting: false,
        liveStatus: "paused_hitl",
        hitlError: detail,
      });
    }
  },
}));
