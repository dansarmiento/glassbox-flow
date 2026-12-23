import type { ReactElement, ReactNode } from "react";
import type { ArtifactEnvelope, LensMode } from "./types";

export const MAX_DISPLAY_META_KEYS = 12;
export const MAX_DISPLAY_META_VALUE_LEN = 120;

export type DisplayMetaValue = string | number | boolean;
export type DisplayMetaEntry = readonly [string, DisplayMetaValue];

export function truncateDisplayMetaValue(value: DisplayMetaValue): string {
  const raw = String(value);
  if (raw.length <= MAX_DISPLAY_META_VALUE_LEN) {
    return raw;
  }
  return `${raw.slice(0, MAX_DISPLAY_META_VALUE_LEN - 1)}…`;
}

export function mergeDisplayMeta(
  envelopeMeta?: Readonly<Record<string, DisplayMetaValue>>,
  artifactMeta?: Readonly<Record<string, DisplayMetaValue>>,
): readonly DisplayMetaEntry[] {
  const merged = new Map<string, DisplayMetaValue>();
  if (envelopeMeta) {
    for (const [k, v] of Object.entries(envelopeMeta)) {
      merged.set(k, v);
    }
  }
  if (artifactMeta) {
    for (const [k, v] of Object.entries(artifactMeta)) {
      merged.set(k, v);
    }
  }
  const bounded: DisplayMetaEntry[] = [];
  for (const [k, v] of merged.entries()) {
    if (bounded.length >= MAX_DISPLAY_META_KEYS) {
      break;
    }
    const cleanVal =
      typeof v === "string" ? truncateDisplayMetaValue(v) : v;
    bounded.push([k, cleanVal] as const);
  }
  return bounded;
}

export function truncateSha256(sha256: string, head = 10, tail = 6): string {
  if (sha256.length <= head + tail + 3) {
    return sha256;
  }
  return `${sha256.slice(0, head)}…${sha256.slice(-tail)}`;
}

export function formatBytes(bytes: number): string {
  if (bytes === 0) {
    return "0 B";
  }
  const abs = Math.abs(bytes);
  const units = ["B", "KB", "MB", "GB", "TB"] as const;
  let unitIdx = 0;
  let val = abs;
  while (val >= 1024 && unitIdx < units.length - 1) {
    val /= 1024;
    unitIdx += 1;
  }
  const formatted = unitIdx === 0 ? String(Math.round(val)) : val.toFixed(1);
  const unit = units[unitIdx] ?? "B";
  return `${bytes < 0 ? "-" : ""}${formatted} ${unit}`;
}

export function formatInteger(value: number): string {
  return value.toLocaleString("en-US");
}

export interface LineageValueProps {
  readonly value: string | number | boolean | null | undefined;
  readonly activeLineageValue: string | null;
  readonly className?: string;
  readonly nullLabel?: string;
}

export function LineageValue({
  value,
  activeLineageValue,
  className,
  nullLabel = "—",
}: LineageValueProps): ReactElement {
  const text = value === null || value === undefined ? nullLabel : String(value);
  const needle = activeLineageValue?.trim() ?? "";

  if (needle.length === 0 || !text.includes(needle)) {
    return <span className={className}>{text}</span>;
  }

  const parts: ReactNode[] = [];
  let cursor = 0;
  let matchIdx = text.indexOf(needle, cursor);
  let keyCounter = 0;

  while (matchIdx !== -1) {
    if (matchIdx > cursor) {
      parts.push(text.slice(cursor, matchIdx));
    }
    parts.push(
      <mark
        key={`lm-${keyCounter}`}
        data-lineage-match="true"
        className="rounded bg-[#22D3EE]/15 px-1 text-[#22D3EE] ring-1 ring-[#22D3EE]/40"
      >
        {needle}
      </mark>,
    );
    keyCounter += 1;
    cursor = matchIdx + needle.length;
    matchIdx = text.indexOf(needle, cursor);
  }

  if (cursor < text.length) {
    parts.push(text.slice(cursor));
  }

  return <span className={className}>{parts}</span>;
}

const ROLE_STYLES: Readonly<Record<ArtifactEnvelope["role"], string>> = {
  input: "border-[#22D3EE]/40 bg-[#22D3EE]/10 text-[#22D3EE]",
  intermediate: "border-[#243047] bg-[#1A2234] text-slate-300",
  output: "border-[#10B981]/40 bg-[#10B981]/10 text-[#10B981]",
};

export interface ArtifactCardHeaderProps {
  readonly envelope: ArtifactEnvelope;
  readonly artifactDisplayMeta?: Readonly<Record<string, DisplayMetaValue>>;
  readonly lens: LensMode;
  readonly activeLineageValue: string | null;
  readonly badge?: ReactNode;
}

export function ArtifactCardHeader({
  envelope,
  artifactDisplayMeta,
  lens,
  activeLineageValue,
  badge,
}: ArtifactCardHeaderProps): ReactElement {
  const metaEntries = mergeDisplayMeta(envelope.display_meta, artifactDisplayMeta);

  return (
    <header className="min-w-0 space-y-2 border-b border-[#243047] pb-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 min-w-0">
          <span
            className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${ROLE_STYLES[envelope.role]}`}
          >
            {envelope.role}
          </span>
          <span className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 font-mono text-[10px] text-slate-400">
            {envelope.artifact_type}
          </span>
          {badge}
        </div>
        {lens === "developer" && (
          <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-400">
            <span
              data-testid="artifact-header-id"
              className="rounded border border-[#243047] bg-[#090D14] px-1.5 py-0.5 text-slate-300"
            >
              {envelope.artifact_id}
            </span>
            <span className="tabular-nums text-slate-500">
              iter {envelope.iteration}
            </span>
          </div>
        )}
      </div>

      <h3 className="text-sm font-semibold leading-snug text-slate-100 break-words">
        <LineageValue
          value={envelope.business_caption}
          activeLineageValue={activeLineageValue}
        />
      </h3>

      {lens === "developer" && envelope.dev_notes && (
        <p
          data-testid="artifact-dev-notes"
          className="rounded border border-[#243047] bg-[#1A2234]/80 px-2.5 py-1.5 font-mono text-xs leading-relaxed text-slate-300 break-words"
        >
          <LineageValue
            value={envelope.dev_notes}
            activeLineageValue={activeLineageValue}
          />
        </p>
      )}

      {metaEntries.length > 0 && (
        <div
          data-testid="artifact-display-meta"
          className="flex flex-wrap items-center gap-1.5 pt-0.5"
        >
          {metaEntries.map(([key, val]) => (
            <span
              key={key}
              className="inline-flex max-w-full items-center gap-1 rounded border border-[#243047] bg-[#1A2234] px-2 py-0.5 text-[11px] text-slate-300"
            >
              <span className="font-mono text-slate-400">{key}:</span>
              <LineageValue
                value={val}
                activeLineageValue={activeLineageValue}
                className={
                  typeof val === "number"
                    ? "font-mono tabular-nums text-slate-100"
                    : "font-mono text-slate-200 truncate"
                }
              />
            </span>
          ))}
        </div>
      )}
    </header>
  );
}
