import { useEffect, useRef, type ReactElement } from "react";
import type { LensMode } from "./components/artifacts/types";
import { ArtifactStage } from "./components/chrome/ArtifactStage";
import { HeaderBar } from "./components/chrome/HeaderBar";
import { ScrubberBar } from "./components/chrome/ScrubberBar";
import { PipelineRail } from "./components/rail/PipelineRail";
import { useGlassboxStore, type InitialLoadOptions } from "./store/useGlassboxStore";

function parseInitialQueryParams(): InitialLoadOptions {
  if (typeof window === "undefined") {
    return {};
  }
  const params = new URLSearchParams(window.location.search);
  const traceId = params.get("trace");
  const runId = params.get("run");
  const rawStep = params.get("step");
  const rawLens = params.get("lens");
  const rawLineage = params.get("lineage");

  let step: number | null = null;
  if (rawStep !== null && rawStep.trim() !== "") {
    const parsed = Number(rawStep);
    if (Number.isInteger(parsed) && parsed >= 0) {
      step = parsed;
    }
  }

  let lens: LensMode | null = null;
  if (rawLens === "customer" || rawLens === "developer") {
    lens = rawLens;
  }

  return {
    traceId: traceId && traceId.trim().length > 0 ? traceId.trim() : null,
    runId: runId && runId.trim().length > 0 ? runId.trim() : null,
    step,
    lens,
    lineageKey: rawLineage && rawLineage.trim().length > 0 ? rawLineage.trim() : null,
  };
}

function isEditableEventTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") {
    return true;
  }
  return target.isContentEditable;
}

export function App(): ReactElement {
  const manifestError = useGlassboxStore((s) => s.manifestError);
  const sessionMode = useGlassboxStore((s) => s.sessionMode);
  const activeTraceId = useGlassboxStore((s) => s.activeTraceId);
  const liveRunId = useGlassboxStore((s) => s.liveRunId);
  const stepIndex = useGlassboxStore((s) => s.stepIndex);
  const lens = useGlassboxStore((s) => s.lens);
  const activeLineageKey = useGlassboxStore((s) => s.activeLineageKey);
  const isPlaying = useGlassboxStore((s) => s.isPlaying);

  const loadManifest = useGlassboxStore((s) => s.loadManifest);
  const disconnectLiveRun = useGlassboxStore((s) => s.disconnectLiveRun);
  const stepNext = useGlassboxStore((s) => s.stepNext);
  const stepPrev = useGlassboxStore((s) => s.stepPrev);
  const togglePlay = useGlassboxStore((s) => s.togglePlay);
  const jumpToStage0 = useGlassboxStore((s) => s.jumpToStage0);
  const toggleLens = useGlassboxStore((s) => s.toggleLens);
  const toggleRailExpanded = useGlassboxStore((s) => s.toggleRailExpanded);

  const didInitRef = useRef(false);

  // Initial load from URL query params + relative ./traces/manifest.json.
  useEffect(() => {
    if (didInitRef.current) {
      return;
    }
    didInitRef.current = true;
    const initial = parseInitialQueryParams();
    void loadManifest(initial);
    return () => {
      didInitRef.current = false;
      disconnectLiveRun();
    };
  }, [loadManifest, disconnectLiveRun]);

  // Sync URL query params cleanly while preserving relative path/subpath.
  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    const params = new URLSearchParams(window.location.search);
    if (sessionMode === "live") {
      if (!liveRunId) {
        return;
      }
      params.delete("trace");
      params.set("run", liveRunId);
      params.set("step", String(stepIndex));
      params.set("lens", lens);
    } else {
      if (!activeTraceId) {
        return;
      }
      params.set("trace", activeTraceId);
      params.set("step", String(stepIndex));
      params.set("lens", lens);
    }

    if (activeLineageKey) {
      params.set("lineage", activeLineageKey);
    } else {
      params.delete("lineage");
    }

    const nextQuery = params.toString();
    const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ""}${window.location.hash}`;
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== currentUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }, [sessionMode, activeTraceId, liveRunId, stepIndex, lens, activeLineageKey]);

  // Auto-playback interval.
  useEffect(() => {
    if (!isPlaying) {
      return;
    }
    const timer = window.setInterval(() => {
      stepNext();
    }, 1400);
    return () => {
      window.clearInterval(timer);
    };
  }, [isPlaying, stepNext]);

  // Global keyboard shortcuts (ignoring form controls & editable targets).
  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent): void => {
      if (event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      if (isEditableEventTarget(event.target)) {
        return;
      }

      switch (event.key) {
        case "ArrowLeft":
          event.preventDefault();
          stepPrev();
          break;
        case "ArrowRight":
          event.preventDefault();
          stepNext();
          break;
        case " ":
          event.preventDefault();
          togglePlay();
          break;
        case "0":
          event.preventDefault();
          jumpToStage0();
          break;
        case "l":
        case "L":
          event.preventDefault();
          toggleLens();
          break;
        case "r":
        case "R":
          event.preventDefault();
          toggleRailExpanded();
          break;
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [stepPrev, stepNext, togglePlay, jumpToStage0, toggleLens, toggleRailExpanded]);

  return (
    <div
      data-testid="glassbox-app"
      className="h-screen w-screen flex flex-col overflow-hidden bg-[#090D14] text-slate-100"
    >
      <HeaderBar />

      {manifestError ? (
        <main className="flex-1 min-h-0 flex items-center justify-center p-6">
          <div
            data-testid="manifest-error"
            className="max-w-md rounded-lg border border-[#EF4444]/60 bg-[#111827] p-5 space-y-3"
          >
            <div className="font-mono text-xs font-semibold uppercase tracking-wider text-[#EF4444]">
              Manifest Load Failed
            </div>
            <p className="text-xs text-slate-300 leading-relaxed">{manifestError}</p>
            <button
              type="button"
              onClick={() => void loadManifest(parseInitialQueryParams())}
              className="rounded border border-[#22D3EE] bg-[#1A2234] px-3 py-1.5 font-mono text-xs text-[#22D3EE] hover:bg-[#22D3EE]/10 transition-colors cursor-pointer"
            >
              Retry ./traces/manifest.json
            </button>
          </div>
        </main>
      ) : (
        <>
          <PipelineRail />
          <ArtifactStage />
          <ScrubberBar />
        </>
      )}
    </div>
  );
}

export default App;
