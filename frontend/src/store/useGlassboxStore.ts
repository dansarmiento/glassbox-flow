import { create } from "zustand";
import type { LensMode } from "../components/artifacts/types";
import type { GlassboxAgUiEvent } from "../contracts/generated";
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

      set({
        manifest: data,
        manifestLoading: false,
        manifestError: null,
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
    const { frames } = get();
    set({
      stepIndex: clampStep(index, frames.length),
      focusedDocId: null,
    });
  },

  stepNext: (): void => {
    const { stepIndex, frames, isPlaying } = get();
    if (frames.length === 0) {
      return;
    }
    if (stepIndex >= frames.length - 1) {
      if (isPlaying) {
        set({ isPlaying: false });
      }
      return;
    }
    set({
      stepIndex: stepIndex + 1,
      focusedDocId: null,
    });
  },

  stepPrev: (): void => {
    const { stepIndex } = get();
    if (stepIndex <= 0) {
      set({ isPlaying: false });
      return;
    }
    set({
      stepIndex: stepIndex - 1,
      isPlaying: false,
      focusedDocId: null,
    });
  },

  jumpToStage0: (): void => {
    const { reducerState, frames } = get();
    const target = reducerState.stage0ArtifactFrameIndex ?? 0;
    set({
      stepIndex: clampStep(target, frames.length),
      isPlaying: false,
      focusedDocId: null,
    });
  },

  jumpToNode: (nodeId: string): void => {
    const { reducerState, frames } = get();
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
      });
      return;
    }

    if (nodeSnap.lastGuardrailFrameIndex !== null) {
      set({
        stepIndex: clampStep(nodeSnap.lastGuardrailFrameIndex, frames.length),
        isPlaying: false,
        focusedDocId: null,
      });
      return;
    }

    const fallbackFrame = nodeSnap.lastFrameByIteration[nodeSnap.latestIteration];
    if (typeof fallbackFrame === "number") {
      set({
        stepIndex: clampStep(fallbackFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
      });
    }
  },

  jumpToNodeIteration: (nodeId: string, iteration: number): void => {
    const { reducerState, frames } = get();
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
      });
      return;
    }

    const iterFrame = nodeSnap.lastFrameByIteration[iteration];
    if (typeof iterFrame === "number") {
      set({
        stepIndex: clampStep(iterFrame, frames.length),
        isPlaying: false,
        focusedDocId: null,
      });
    }
  },

  jumpToArtifact: (artifactId: string): void => {
    const { reducerState, frames } = get();
    const record = reducerState.artifactsById[artifactId];
    if (!record || frames.length === 0) {
      return;
    }
    set({
      stepIndex: clampStep(record.envelope.frame_index, frames.length),
      isPlaying: false,
      focusedDocId: null,
    });
  },

  jumpToEvidenceRef: (refId: string): void => {
    const { reducerState, frames } = get();
    const target = reducerState.evidenceIndex[refId];
    if (!target || frames.length === 0) {
      return;
    }
    set({
      stepIndex: clampStep(target.frameIndex, frames.length),
      isPlaying: false,
      focusedDocId: target.docId ?? null,
    });
  },

  appendEvent: (event: GlassboxAgUiEvent, followTail = true): void => {
    const { reducerState, stepIndex, frames } = get();
    const wasAtTail = frames.length === 0 || stepIndex === frames.length - 1;
    const nextState = reduceNextEvent(reducerState, event);
    const nextFrames = nextState.frames;
    const nextStep =
      followTail && wasAtTail && nextFrames.length > 0 ? nextFrames.length - 1 : stepIndex;

    set({
      reducerState: nextState,
      frames: nextFrames,
      stepIndex: clampStep(nextStep, nextFrames.length),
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
    const { isPlaying, stepIndex, frames } = get();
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
    });
  },

  stopPlay: (): void => {
    set({ isPlaying: false });
  },
}));
