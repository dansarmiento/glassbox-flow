import { Check, Copy, ExternalLink, Radio } from "lucide-react";
import { useState, type ReactElement } from "react";
import type { GlassboxMetadata } from "../../contracts/generated";
import type { SessionMode } from "../../store/liveSseAdapter";
import { resolveTelemetryLinks, type TelemetryBaseUris } from "../../store/telemetryLinks";

export interface TelemetryFooterProps {
  readonly metadata: GlassboxMetadata;
  readonly telemetryBaseUris: TelemetryBaseUris | null;
  readonly sessionMode?: SessionMode;
}

export function TelemetryFooter({
  metadata,
  telemetryBaseUris,
  sessionMode,
}: TelemetryFooterProps): ReactElement {
  const [copied, setCopied] = useState(false);

  const isStaticExport = sessionMode === "export";
  const telemetry = metadata.telemetry;
  const links = resolveTelemetryLinks(telemetry, telemetryBaseUris);
  const copyValue = links.mlflowTraceId ?? links.otelTraceId ?? metadata.node_id;

  const handleCopy = (): void => {
    if (typeof navigator !== "undefined" && navigator.clipboard) {
      void navigator.clipboard.writeText(copyValue);
    }
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1400);
  };

  return (
    <footer
      data-testid="telemetry-footer"
      className="rounded-lg border border-[#243047] bg-[#111827] px-4 py-3 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3 min-w-0">
          <div className="flex items-center gap-1.5 text-slate-200 font-medium">
            <Radio className="w-3.5 h-3.5 text-[#22D3EE]" />
            <span>Local Telemetry (Read-Only)</span>
          </div>

          {isStaticExport && (
            <span
              data-testid="telemetry-static-export-hint"
              className="rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 font-mono text-[10px] text-slate-400"
            >
              Static Export · Local-only links
            </span>
          )}

          {links.mlflowTraceId && (
            <span className="font-mono-tabular text-[11px] text-slate-400">
              mlflow: <span className="text-slate-200">{links.mlflowTraceId}</span>
            </span>
          )}

          {links.otelTraceId && (
            <span className="font-mono-tabular text-[11px] text-slate-400">
              otel: <span className="text-slate-200">{links.otelTraceId.slice(0, 16)}…</span>
            </span>
          )}

          {links.otelSpanId && (
            <span className="font-mono-tabular text-[11px] text-slate-400">
              span: <span className="text-slate-200">{links.otelSpanId}</span>
            </span>
          )}

          {typeof telemetry?.latency_ms === "number" && (
            <span className="rounded border border-[#243047] bg-[#1A2234] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[#22D3EE]">
              {telemetry.latency_ms.toFixed(1)} ms
            </span>
          )}

          {telemetry?.token_usage && (
            <span className="rounded border border-[#243047] bg-[#1A2234] px-1.5 py-0.5 font-mono-tabular text-[10px] text-slate-300">
              {telemetry.token_usage.prompt_tokens}p / {telemetry.token_usage.completion_tokens}c (
              {telemetry.token_usage.total_tokens} tok)
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {links.mlflowUrl && (
            <a
              data-testid="deep-link-mlflow"
              href={links.mlflowUrl}
              target="_blank"
              rel="noopener noreferrer"
              title={
                isStaticExport
                  ? "Local-only deep link — requires MLflow 3 running on 127.0.0.1:5050"
                  : undefined
              }
              className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2.5 py-1 font-mono text-[11px] text-[#22D3EE] hover:border-[#22D3EE] transition-colors"
            >
              <span>MLflow 3 (:5050)</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}

          {links.phoenixUrl && (
            <a
              data-testid="deep-link-phoenix"
              href={links.phoenixUrl}
              target="_blank"
              rel="noopener noreferrer"
              title={
                isStaticExport
                  ? "Local-only deep link — requires Arize Phoenix running on 127.0.0.1:6007"
                  : undefined
              }
              className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2.5 py-1 font-mono text-[11px] text-[#10B981] hover:border-[#10B981] transition-colors"
            >
              <span>Phoenix (:6007)</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          )}

          <button
            type="button"
            data-testid="copy-trace-id"
            onClick={handleCopy}
            className="inline-flex items-center gap-1 rounded border border-[#243047] bg-[#090D14] px-2.5 py-1 font-mono text-[11px] text-slate-200 hover:border-slate-500 transition-colors cursor-pointer"
          >
            {copied ? (
              <>
                <Check className="w-3 h-3 text-[#10B981]" />
                <span className="text-[#10B981]">Copied</span>
              </>
            ) : (
              <>
                <Copy className="w-3 h-3" />
                <span>Copy Trace ID</span>
              </>
            )}
          </button>
        </div>
      </div>
    </footer>
  );
}
