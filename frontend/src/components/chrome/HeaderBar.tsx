import { Activity, GitBranch, ShieldCheck, ShieldOff } from "lucide-react";
import type { ChangeEvent, ReactElement } from "react";
import { useGlassboxStore } from "../../store/useGlassboxStore";

export function HeaderBar(): ReactElement {
  const manifest = useGlassboxStore((s) => s.manifest);
  const activeTraceId = useGlassboxStore((s) => s.activeTraceId);
  const sessionMode = useGlassboxStore((s) => s.sessionMode);
  const liveRunId = useGlassboxStore((s) => s.liveRunId);
  const liveStatus = useGlassboxStore((s) => s.liveStatus);
  const frames = useGlassboxStore((s) => s.frames);
  const stepIndex = useGlassboxStore((s) => s.stepIndex);
  const reducerState = useGlassboxStore((s) => s.reducerState);
  const lens = useGlassboxStore((s) => s.lens);
  const activeLineageKey = useGlassboxStore((s) => s.activeLineageKey);
  const selectTrace = useGlassboxStore((s) => s.selectTrace);
  const setLens = useGlassboxStore((s) => s.setLens);
  const setActiveLineageKey = useGlassboxStore((s) => s.setActiveLineageKey);

  const currentFrame = frames[stepIndex] ?? null;
  const activeEntry = manifest?.traces.find((t) => t.id === activeTraceId) ?? null;

  const zeroPhiLabel =
    currentFrame?.zeroPhiBadge ??
    reducerState.zeroPhiBadge ??
    activeEntry?.zero_phi_badge ??
    "100% SYNTHETIC — ZERO PHI";

  const accessContext = currentFrame?.metadata.access_context ?? null;
  const lineageEntries = Object.entries(
    currentFrame?.metadata.lineage_keys ?? reducerState.lineageKeys ?? activeEntry?.lineage_keys ?? {},
  );

  const handleTraceChange = (event: ChangeEvent<HTMLSelectElement>): void => {
    const nextId = event.target.value;
    if (nextId) {
      void selectTrace(nextId, null);
    }
  };

  const handleLineageChange = (event: ChangeEvent<HTMLSelectElement>): void => {
    const nextKey = event.target.value;
    setActiveLineageKey(nextKey.length > 0 ? nextKey : null);
  };

  const accessTooltip = accessContext
    ? [
        `Auth: ${accessContext.auth_mode}`,
        `Principal: ${accessContext.principal_label}`,
        `Fail-closed: ${accessContext.fail_closed_enforced ? "enforced" : "off"}`,
        accessContext.allowed_scopes?.length
          ? `Scopes: ${accessContext.allowed_scopes.join(", ")}`
          : null,
        accessContext.masked_columns?.length
          ? `Masked: ${accessContext.masked_columns.join(", ")}`
          : null,
      ]
        .filter(Boolean)
        .join(" | ")
    : "Access context pending";

  const liveDotClass =
    liveStatus === "paused_hitl" || liveStatus === "reconnecting"
      ? "bg-[#F59E0B]"
      : liveStatus === "error"
        ? "bg-[#EF4444]"
        : liveStatus === "completed"
          ? "bg-[#10B981]"
          : liveStatus === "live" || liveStatus === "connecting" || liveStatus === "resuming"
            ? "bg-[#22D3EE]"
            : "bg-slate-500";

  return (
    <header
      data-testid="header-bar"
      className="h-12 w-full shrink-0 border-b border-[#243047] bg-[#111827] px-3 flex items-center justify-between gap-2 overflow-hidden"
    >
      {/* Left: Brand, Trace Selector / Live Run Pill, Zero-PHI Badge */}
      <div className="flex items-center gap-2 min-w-0">
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="inline-flex h-6 w-6 items-center justify-center rounded border border-[#22D3EE]/50 bg-[#090D14] text-[#22D3EE]">
            <Activity className="w-3.5 h-3.5" />
          </span>
          <span className="font-mono text-xs font-semibold tracking-tight text-slate-100 whitespace-nowrap">
            glassbox-flow
          </span>
        </div>

        <span className="h-4 w-px bg-[#243047] shrink-0" aria-hidden="true" />

        {sessionMode === "live" ? (
          <div
            data-testid="live-run-pill"
            title={
              liveRunId
                ? `Live Run ${liveRunId} (${liveStatus})`
                : `Live SSE Session (${liveStatus})`
            }
            className="inline-flex h-7 items-center gap-1.5 rounded border border-[#22D3EE]/50 bg-[#1A2234] px-2.5 font-mono text-[11px] text-slate-100 max-w-[180px] xl:max-w-[235px] shrink-0"
          >
            <span className={`h-2 w-2 rounded-full shrink-0 ${liveDotClass}`} aria-hidden="true" />
            <span className="text-[#22D3EE] font-semibold shrink-0">LIVE</span>
            <span className="text-slate-500 shrink-0">·</span>
            <span className="truncate text-slate-200">{liveRunId ?? "Ready"}</span>
          </div>
        ) : (
          <>
            <label className="sr-only" htmlFor="glassbox-trace-select">
              Select Trace Bundle
            </label>
            <select
              id="glassbox-trace-select"
              data-testid="trace-selector"
              value={activeTraceId ?? ""}
              onChange={handleTraceChange}
              disabled={!manifest || manifest.traces.length === 0}
              className="h-7 w-[180px] xl:w-[240px] shrink-0 truncate rounded border border-[#243047] bg-[#090D14] px-2 text-xs text-slate-100 focus:border-[#22D3EE] focus:outline-none cursor-pointer"
            >
              {manifest?.traces.map((entry) => (
                <option key={entry.id} value={entry.id} className="bg-[#111827] text-slate-100">
                  {`${entry.title} · ${entry.pipeline_mode}`}
                </option>
              )) ?? <option value="">Loading traces...</option>}
            </select>
            {sessionMode === "export" && (
              <span
                data-testid="static-export-badge"
                title="Self-contained offline static bundle (no live backend)"
                className="inline-flex h-7 items-center rounded border border-[#22D3EE]/35 bg-[#1A2234] px-2 font-mono text-[10px] font-semibold uppercase tracking-wider text-slate-300 shrink-0 whitespace-nowrap"
              >
                STATIC EXPORT
              </span>
            )}
          </>
        )}

        <div
          data-testid="zero-phi-badge"
          title={zeroPhiLabel}
          className="inline-flex h-7 items-center gap-1.5 rounded border border-[#10B981]/50 bg-[#10B981]/10 px-2 text-[10px] font-mono font-medium text-[#10B981] max-w-[170px] xl:max-w-[235px] shrink-0"
        >
          <ShieldCheck className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">{zeroPhiLabel}</span>
        </div>
      </div>

      {/* Right: AccessContext, Lineage Threading, Dual-Lens Toggle */}
      <div className="flex items-center gap-2 min-w-0 shrink-0">
        {accessContext && (
          <div
            data-testid="access-context-pill"
            title={accessTooltip}
            className="hidden md:inline-flex h-7 items-center gap-1.5 rounded border border-[#243047] bg-[#1A2234] px-2 font-mono text-[10px] text-slate-200 max-w-[210px] xl:max-w-[270px]"
          >
            {accessContext.fail_closed_enforced ? (
              <ShieldCheck className="w-3.5 h-3.5 shrink-0 text-[#10B981]" />
            ) : (
              <ShieldOff className="w-3.5 h-3.5 shrink-0 text-[#EF4444]" />
            )}
            <span className="text-[#22D3EE] shrink-0">{accessContext.auth_mode}</span>
            <span className="text-slate-500">·</span>
            <span className="truncate text-slate-300">{accessContext.principal_label}</span>
          </div>
        )}

        <div className="flex items-center gap-1 shrink-0">
          <GitBranch
            className={`w-3.5 h-3.5 shrink-0 ${
              activeLineageKey ? "text-[#22D3EE]" : "text-slate-500"
            }`}
            aria-hidden="true"
          />
          <label className="sr-only" htmlFor="glassbox-lineage-select">
            Record Threading Lineage Key
          </label>
          <select
            id="glassbox-lineage-select"
            data-testid="lineage-selector"
            value={activeLineageKey ?? ""}
            onChange={handleLineageChange}
            className={`h-7 w-[150px] xl:w-[195px] truncate rounded border px-2 font-mono text-[11px] focus:outline-none cursor-pointer transition-colors ${
              activeLineageKey
                ? "border-[#22D3EE] bg-[#1A2234] text-[#22D3EE]"
                : "border-[#243047] bg-[#090D14] text-slate-300 hover:border-slate-500"
            }`}
          >
            <option value="" className="bg-[#111827] text-slate-300">
              Thread: Off
            </option>
            {lineageEntries.map(([key, value]) => (
              <option key={key} value={key} className="bg-[#111827] text-slate-100">
                {key}: {value}
              </option>
            ))}
          </select>
        </div>

        <div
          data-testid="lens-toggle"
          data-lens={lens}
          role="group"
          aria-label="Inspection Lens"
          className="inline-flex h-7 items-center rounded border border-[#243047] bg-[#090D14] p-0.5 shrink-0"
        >
          <button
            type="button"
            data-testid="lens-customer"
            aria-pressed={lens === "customer"}
            onClick={() => setLens("customer")}
            className={`h-6 rounded px-2.5 text-[11px] font-medium cursor-pointer ${
              lens === "customer"
                ? "bg-[#22D3EE] text-[#090D14] font-semibold"
                : "text-slate-400 hover:text-slate-100"
            }`}
          >
            Customer
          </button>
          <button
            type="button"
            data-testid="lens-developer"
            aria-pressed={lens === "developer"}
            onClick={() => setLens("developer")}
            className={`h-6 rounded px-2.5 text-[11px] font-medium cursor-pointer ${
              lens === "developer"
                ? "bg-[#22D3EE] text-[#090D14] font-semibold"
                : "text-slate-400 hover:text-slate-100"
            }`}
          >
            Developer
          </button>
        </div>
      </div>
    </header>
  );
}
