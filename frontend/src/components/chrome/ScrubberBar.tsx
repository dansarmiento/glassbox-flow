import {
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Database,
  ExternalLink,
  Pause,
  Play,
  Radio,
} from "lucide-react";
import { useState, type ChangeEvent, type ReactElement } from "react";
import type { LiveConnectionStatus } from "../../store/liveSseAdapter";
import { resolveTelemetryLinks } from "../../store/telemetryLinks";
import { useGlassboxStore } from "../../store/useGlassboxStore";

const LIVE_STATUS_LABELS: Readonly<Record<LiveConnectionStatus, string>> = {
  idle: "IDLE",
  connecting: "CONNECTING",
  live: "LIVE",
  paused_hitl: "PAUSED (HITL)",
  resuming: "RESUMING",
  completed: "COMPLETED",
  reconnecting: "RECONNECTING",
  error: "ERROR",
};

const LIVE_STATUS_STYLES: Readonly<Record<LiveConnectionStatus, string>> = {
  idle: "border-[#243047] bg-[#1A2234] text-slate-300",
  connecting: "border-[#22D3EE]/50 bg-[#22D3EE]/10 text-[#22D3EE]",
  live: "border-[#10B981]/60 bg-[#10B981]/15 text-[#10B981]",
  paused_hitl: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
  resuming: "border-[#22D3EE]/60 bg-[#22D3EE]/15 text-[#22D3EE]",
  completed: "border-[#10B981]/50 bg-[#1A2234] text-[#10B981]",
  reconnecting: "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B]",
  error: "border-[#EF4444]/60 bg-[#EF4444]/15 text-[#EF4444]",
};

export function ScrubberBar(): ReactElement {
  const manifest = useGlassboxStore((s) => s.manifest);
  const frames = useGlassboxStore((s) => s.frames);
  const stepIndex = useGlassboxStore((s) => s.stepIndex);
  const lens = useGlassboxStore((s) => s.lens);
  const isPlaying = useGlassboxStore((s) => s.isPlaying);
  const sessionMode = useGlassboxStore((s) => s.sessionMode);
  const liveStatus = useGlassboxStore((s) => s.liveStatus);
  const followLive = useGlassboxStore((s) => s.followLive);
  const setStep = useGlassboxStore((s) => s.setStep);
  const stepPrev = useGlassboxStore((s) => s.stepPrev);
  const stepNext = useGlassboxStore((s) => s.stepNext);
  const jumpToStage0 = useGlassboxStore((s) => s.jumpToStage0);
  const togglePlay = useGlassboxStore((s) => s.togglePlay);
  const setFollowLive = useGlassboxStore((s) => s.setFollowLive);

  const [copied, setCopied] = useState(false);

  const totalFrames = frames.length;
  const currentFrame = frames[stepIndex] ?? null;
  const links = resolveTelemetryLinks(
    currentFrame?.metadata.telemetry,
    manifest?.telemetry_base_uris,
  );
  const traceIdToCopy =
    links.mlflowTraceId ?? links.otelTraceId ?? currentFrame?.metadata.node_id ?? "";

  const handleSliderChange = (event: ChangeEvent<HTMLInputElement>): void => {
    setStep(Number(event.target.value));
  };

  const handleCopyTraceId = (): void => {
    if (!traceIdToCopy) {
      return;
    }
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(traceIdToCopy);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  };

  return (
    <footer
      data-testid="scrubber-bar"
      className="h-[52px] w-full shrink-0 border-t border-[#243047] bg-[#111827] px-3 flex items-center gap-2.5 overflow-hidden"
    >
      {/* Transport Controls */}
      <div className="flex items-center gap-1.5 shrink-0">
        <button
          type="button"
          data-testid="scrubber-stage0"
          onClick={jumpToStage0}
          disabled={totalFrames === 0}
          title="Jump to Stage 0 Origin (0)"
          className="inline-flex h-8 items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 font-mono text-[11px] text-[#10B981] hover:border-[#10B981] disabled:opacity-40 transition-colors cursor-pointer"
        >
          <Database className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">Stage 0</span>
        </button>

        <button
          type="button"
          data-testid="scrubber-prev"
          onClick={stepPrev}
          disabled={totalFrames === 0 || stepIndex <= 0}
          title="Previous Step (←)"
          aria-label="Previous Step"
          className="inline-flex h-8 w-8 items-center justify-center rounded border border-[#243047] bg-[#090D14] text-slate-200 hover:border-[#22D3EE] hover:text-[#22D3EE] disabled:opacity-40 transition-colors cursor-pointer"
        >
          <ChevronLeft className="w-4 h-4" />
        </button>

        <button
          type="button"
          data-testid="scrubber-play"
          data-playing={isPlaying ? "true" : "false"}
          onClick={togglePlay}
          disabled={totalFrames === 0}
          title={isPlaying ? "Pause Replay (Space)" : "Play Replay (Space)"}
          aria-label={isPlaying ? "Pause Replay" : "Play Replay"}
          className={`inline-flex h-8 w-8 items-center justify-center rounded border transition-colors cursor-pointer disabled:opacity-40 ${
            isPlaying
              ? "border-[#22D3EE] bg-[#22D3EE] text-[#090D14]"
              : "border-[#22D3EE]/60 bg-[#1A2234] text-[#22D3EE] hover:bg-[#22D3EE]/15"
          }`}
        >
          {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
        </button>

        <button
          type="button"
          data-testid="scrubber-next"
          onClick={stepNext}
          disabled={totalFrames === 0 || stepIndex >= totalFrames - 1}
          title="Next Step (→)"
          aria-label="Next Step"
          className="inline-flex h-8 w-8 items-center justify-center rounded border border-[#243047] bg-[#090D14] text-slate-200 hover:border-[#22D3EE] hover:text-[#22D3EE] disabled:opacity-40 transition-colors cursor-pointer"
        >
          <ChevronRight className="w-4 h-4" />
        </button>
      </div>

      {/* Live SSE Controls (strictly omitted in Replay / Export modes) */}
      {sessionMode === "live" && (
        <div className="flex items-center gap-1.5 shrink-0 border-l border-[#243047] pl-2">
          <span
            data-testid="live-status-badge"
            data-live-status={liveStatus}
            className={`inline-flex h-7 items-center gap-1.5 rounded border px-2 font-mono text-[10px] font-semibold uppercase tracking-wider whitespace-nowrap ${LIVE_STATUS_STYLES[liveStatus]}`}
          >
            <Radio className="w-3 h-3 shrink-0" aria-hidden="true" />
            <span>{LIVE_STATUS_LABELS[liveStatus]}</span>
          </span>

          <button
            type="button"
            data-testid="scrubber-follow-live"
            data-following={followLive ? "true" : "false"}
            onClick={() => setFollowLive(!followLive)}
            className={`inline-flex h-7 items-center rounded border px-2 font-mono text-[10px] font-medium whitespace-nowrap transition-colors cursor-pointer ${
              followLive
                ? "border-[#22D3EE] bg-[#22D3EE]/15 text-[#22D3EE]"
                : "border-[#F59E0B]/60 bg-[#F59E0B]/15 text-[#F59E0B] hover:border-[#F59E0B]"
            }`}
          >
            {followLive ? "Follow Live" : "Jump to Live"}
          </button>
        </div>
      )}

      {/* Timeline Slider & Counter */}
      <div className="flex flex-1 items-center gap-2.5 min-w-0">
        <label className="sr-only" htmlFor="glassbox-timeline-slider">
          Timeline Step Scrubber
        </label>
        <input
          id="glassbox-timeline-slider"
          type="range"
          data-testid="scrubber-slider"
          min={0}
          max={Math.max(0, totalFrames - 1)}
          value={Math.min(stepIndex, Math.max(0, totalFrames - 1))}
          disabled={totalFrames <= 1}
          onChange={handleSliderChange}
          className="h-1.5 flex-1 min-w-[60px] accent-[#22D3EE] cursor-pointer"
        />

        <span
          data-testid="scrubber-counter"
          className="font-mono-tabular text-xs font-medium text-slate-100 whitespace-nowrap shrink-0"
        >
          Step {totalFrames > 0 ? stepIndex + 1 : 0} / {totalFrames}
        </span>

        {currentFrame && (
          <span
            title={currentFrame.summaryLabel}
            className={`${
              sessionMode === "live"
                ? "hidden xl:inline-block max-w-[170px]"
                : "hidden lg:inline-block max-w-[210px]"
            } truncate rounded border border-[#243047] bg-[#090D14] px-2 py-0.5 font-mono text-[10px] text-slate-300 shrink-0`}
          >
            {currentFrame.summaryLabel}
          </span>
        )}
      </div>

      {/* Developer Lens Compact Telemetry Shortcuts */}
      {lens === "developer" && (
        <div className="flex items-center gap-1.5 shrink-0 border-l border-[#243047] pl-2.5">
          {links.mlflowUrl && (
            <a
              data-testid="scrubber-deep-link-mlflow"
              href={links.mlflowUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 font-mono text-[10px] text-[#22D3EE] hover:border-[#22D3EE] transition-colors whitespace-nowrap"
            >
              <span>MLflow :5050</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}

          {links.phoenixUrl && (
            <a
              data-testid="scrubber-deep-link-phoenix"
              href={links.phoenixUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex h-7 items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 font-mono text-[10px] text-[#10B981] hover:border-[#10B981] transition-colors whitespace-nowrap"
            >
              <span>Phoenix :6007</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}

          <button
            type="button"
            data-testid="scrubber-copy-trace-id"
            onClick={handleCopyTraceId}
            disabled={!traceIdToCopy}
            className="inline-flex h-7 items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2 font-mono text-[10px] text-slate-200 hover:border-slate-500 disabled:opacity-40 transition-colors cursor-pointer whitespace-nowrap"
          >
            {copied ? (
              <>
                <Check className="w-3 h-3 text-[#10B981]" />
                <span className="text-[#10B981]">Copied</span>
              </>
            ) : (
              <>
                <Copy className="w-3 h-3" />
                <span>Copy ID</span>
              </>
            )}
          </button>
        </div>
      )}
    </footer>
  );
}
