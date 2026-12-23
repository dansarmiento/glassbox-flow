import type { TelemetryPointers } from "../contracts/generated";

export const BANNED_LEGACY_PORTS: readonly number[] = [5000, 5432, 6006, 18080, 8080];

const BANNED_PORT_SET: ReadonlySet<number> = new Set(BANNED_LEGACY_PORTS);

export interface TelemetryBaseUris {
  readonly mlflow_uri?: string | null;
  readonly phoenix_uri?: string | null;
}

export const DEFAULT_TELEMETRY_BASE_URIS: Readonly<{
  mlflow_uri: string;
  phoenix_uri: string;
}> = {
  mlflow_uri: "http://127.0.0.1:5050",
  phoenix_uri: "http://127.0.0.1:6007",
};

export interface ResolvedTelemetryLinks {
  readonly mlflowUrl: string | null;
  readonly phoenixUrl: string | null;
  readonly mlflowTraceId: string | null;
  readonly otelTraceId: string | null;
  readonly otelSpanId: string | null;
  readonly rejectedUrls: readonly string[];
}

export function isValidTelemetryUrl(rawUrl: string | null | undefined): boolean {
  if (typeof rawUrl !== "string") {
    return false;
  }
  const trimmed = rawUrl.trim();
  if (trimmed.length === 0) {
    return false;
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    return false;
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    return false;
  }

  // Reject basic-auth credentials in URLs.
  if (parsed.username !== "" || parsed.password !== "") {
    return false;
  }

  const effectivePort =
    parsed.port !== "" ? Number(parsed.port) : parsed.protocol === "https:" ? 443 : 80;

  if (!Number.isInteger(effectivePort) || effectivePort <= 0 || BANNED_PORT_SET.has(effectivePort)) {
    return false;
  }

  return true;
}

export function sanitizeTelemetryUrl(rawUrl: string | null | undefined): string | null {
  if (!isValidTelemetryUrl(rawUrl)) {
    return null;
  }
  return (rawUrl as string).trim();
}

function trimTrailingSlash(url: string): string {
  return url.replace(/\/+$/, "");
}

export function resolveTelemetryLinks(
  telemetry: TelemetryPointers | null | undefined,
  baseUris?: TelemetryBaseUris | null,
): ResolvedTelemetryLinks {
  const rejectedUrls: string[] = [];
  const mlflowTraceId =
    typeof telemetry?.mlflow_trace_id === "string" && telemetry.mlflow_trace_id.trim().length > 0
      ? telemetry.mlflow_trace_id.trim()
      : null;
  const otelTraceId =
    typeof telemetry?.otel_trace_id === "string" && telemetry.otel_trace_id.trim().length > 0
      ? telemetry.otel_trace_id.trim()
      : null;
  const otelSpanId =
    typeof telemetry?.otel_span_id === "string" && telemetry.otel_span_id.trim().length > 0
      ? telemetry.otel_span_id.trim()
      : null;

  const rawMlflowUrl = telemetry?.deep_links?.mlflow_url;
  let mlflowUrl: string | null = null;
  if (typeof rawMlflowUrl === "string" && rawMlflowUrl.trim().length > 0) {
    const validated = sanitizeTelemetryUrl(rawMlflowUrl);
    if (validated) {
      mlflowUrl = validated;
    } else {
      rejectedUrls.push(rawMlflowUrl.trim());
    }
  } else if (mlflowTraceId) {
    const baseMlflow = sanitizeTelemetryUrl(
      baseUris?.mlflow_uri ?? DEFAULT_TELEMETRY_BASE_URIS.mlflow_uri,
    );
    if (baseMlflow) {
      const candidate = `${trimTrailingSlash(baseMlflow)}/#/traces/${encodeURIComponent(mlflowTraceId)}`;
      mlflowUrl = sanitizeTelemetryUrl(candidate);
    } else if (typeof baseUris?.mlflow_uri === "string" && baseUris.mlflow_uri.trim().length > 0) {
      rejectedUrls.push(baseUris.mlflow_uri.trim());
    }
  }

  const rawPhoenixUrl = telemetry?.deep_links?.phoenix_url;
  let phoenixUrl: string | null = null;
  if (typeof rawPhoenixUrl === "string" && rawPhoenixUrl.trim().length > 0) {
    const validated = sanitizeTelemetryUrl(rawPhoenixUrl);
    if (validated) {
      phoenixUrl = validated;
    } else {
      rejectedUrls.push(rawPhoenixUrl.trim());
    }
  } else if (otelTraceId) {
    const basePhoenix = sanitizeTelemetryUrl(
      baseUris?.phoenix_uri ?? DEFAULT_TELEMETRY_BASE_URIS.phoenix_uri,
    );
    if (basePhoenix) {
      const candidate = `${trimTrailingSlash(basePhoenix)}/projects/glassbox/traces/${encodeURIComponent(otelTraceId)}`;
      phoenixUrl = sanitizeTelemetryUrl(candidate);
    } else if (
      typeof baseUris?.phoenix_uri === "string" &&
      baseUris.phoenix_uri.trim().length > 0
    ) {
      rejectedUrls.push(baseUris.phoenix_uri.trim());
    }
  }

  return {
    mlflowUrl,
    phoenixUrl,
    mlflowTraceId,
    otelTraceId,
    otelSpanId,
    rejectedUrls,
  };
}
