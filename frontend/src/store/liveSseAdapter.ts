import type {
  GlassboxAgUiEvent,
  HitlAction,
  HitlResolution,
} from "../contracts/generated";
import { getGlassboxMetadata, isRecord } from "./eventGuards";

export type LiveConnectionStatus =
  | "idle"
  | "connecting"
  | "live"
  | "paused_hitl"
  | "resuming"
  | "completed"
  | "reconnecting"
  | "error";

export type SessionMode = "replay" | "export" | "live";

export interface LiveSseCallbacks {
  readonly onEvent: (event: GlassboxAgUiEvent) => void;
  readonly onStatusChange: (status: LiveConnectionStatus) => void;
  readonly onError: (message: string) => void;
}

export interface EventSourceLike {
  readonly readyState: number;
  onopen: ((event: Event) => void) | null;
  onmessage: ((event: MessageEvent<string>) => void) | null;
  onerror: ((event: Event) => void) | null;
  close: () => void;
}

export type EventSourceFactory = (url: string) => EventSourceLike;

export interface StartLiveRunResponse {
  readonly run_id: string;
  readonly thread_id?: string;
  readonly status: string;
  readonly events_url: string;
  readonly resume_url: string;
}

export interface HitlResumeRequest {
  readonly action: HitlAction;
  readonly operator_note: string;
  readonly resolved_by?: string;
  readonly artifact_id: string;
}

export interface HitlResumeResponse {
  readonly run_id: string;
  readonly status: string;
  readonly artifact_id: string;
  readonly redacted?: boolean;
  readonly resolution: HitlResolution;
}

export class LiveApiError extends Error {
  public readonly status: number;
  public readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "LiveApiError";
    this.status = status;
    this.detail = detail;
  }
}

const EVENT_SOURCE_CLOSED_READY_STATE = 2;

function getClosedReadyState(): number {
  return typeof EventSource !== "undefined"
    ? EventSource.CLOSED
    : EVENT_SOURCE_CLOSED_READY_STATE;
}

const defaultEventSourceFactory: EventSourceFactory = (url: string): EventSourceLike => {
  if (typeof EventSource === "undefined") {
    throw new Error("Browser EventSource API is not available in this environment.");
  }
  return new EventSource(url);
};

export function normalizeApiBase(apiBase: string): string {
  return apiBase.replace(/\/+$/, "");
}

export function buildLiveEventsUrl(apiBase: string, runId: string): string {
  return `${normalizeApiBase(apiBase)}/runs/${encodeURIComponent(runId)}/events`;
}

export class LiveSseAdapter {
  private readonly callbacks: LiveSseCallbacks;
  private readonly eventSourceFactory: EventSourceFactory;
  private eventSource: EventSourceLike | null = null;
  private status: LiveConnectionStatus = "idle";
  private lastSeenSeq = -1;
  private intentionallyClosed = false;
  private terminalReceived = false;

  constructor(callbacks: LiveSseCallbacks, eventSourceFactory?: EventSourceFactory) {
    this.callbacks = callbacks;
    this.eventSourceFactory = eventSourceFactory ?? defaultEventSourceFactory;
  }

  public getStatus(): LiveConnectionStatus {
    return this.status;
  }

  public getLastSeenSeq(): number {
    return this.lastSeenSeq;
  }

  public connect(eventsUrl: string): void {
    this.disconnect();
    this.intentionallyClosed = false;
    this.terminalReceived = false;
    this.lastSeenSeq = -1;
    this.setStatus("connecting");

    let es: EventSourceLike;
    try {
      es = this.eventSourceFactory(eventsUrl);
    } catch (err) {
      this.setStatus("error");
      this.callbacks.onError(
        err instanceof Error ? err.message : "Failed to initialize live EventSource.",
      );
      return;
    }

    this.eventSource = es;

    es.onopen = (): void => {
      if (this.intentionallyClosed || this.terminalReceived || this.eventSource !== es) {
        return;
      }
      if (this.status === "connecting" || this.status === "reconnecting") {
        this.setStatus("live");
      }
    };

    es.onmessage = (messageEvent: MessageEvent<string>): void => {
      if (this.intentionallyClosed || this.terminalReceived || this.eventSource !== es) {
        return;
      }

      const rawId =
        typeof messageEvent.lastEventId === "string"
          ? messageEvent.lastEventId.trim()
          : "";
      if (rawId.length > 0) {
        const seq = Number(rawId);
        if (Number.isInteger(seq) && seq >= 0) {
          if (seq <= this.lastSeenSeq) {
            return;
          }
          this.lastSeenSeq = seq;
        }
      }

      let parsed: unknown;
      try {
        parsed = JSON.parse(messageEvent.data);
      } catch {
        this.callbacks.onError("Malformed JSON payload received on live SSE stream.");
        return;
      }

      if (!isRecord(parsed) || getGlassboxMetadata(parsed as GlassboxAgUiEvent) === null) {
        return;
      }

      const agUiEvent = parsed as GlassboxAgUiEvent;

      if (agUiEvent.type === "RUN_FINISHED") {
        this.terminalReceived = true;
        this.disconnect();
        this.setStatus("completed");
        this.callbacks.onEvent(agUiEvent);
        return;
      }

      if (agUiEvent.type === "RUN_ERROR") {
        this.terminalReceived = true;
        this.disconnect();
        this.setStatus("error");
        const errorMessage =
          typeof agUiEvent.message === "string" && agUiEvent.message.trim().length > 0
            ? agUiEvent.message
            : "Live run ended with RUN_ERROR.";
        this.callbacks.onError(errorMessage);
        this.callbacks.onEvent(agUiEvent);
        return;
      }

      if (this.status === "connecting" || this.status === "reconnecting") {
        this.setStatus("live");
      }
      this.callbacks.onEvent(agUiEvent);
    };

    es.onerror = (): void => {
      if (this.intentionallyClosed || this.terminalReceived || this.eventSource !== es) {
        return;
      }
      if (es.readyState === getClosedReadyState()) {
        this.disconnect();
        this.setStatus("error");
        this.callbacks.onError("Live SSE connection closed unexpectedly.");
        return;
      }
      this.setStatus("reconnecting");
    };
  }

  public disconnect(): void {
    this.intentionallyClosed = true;
    if (this.eventSource !== null) {
      const es = this.eventSource;
      this.eventSource = null;
      es.onopen = null;
      es.onmessage = null;
      es.onerror = null;
      es.close();
    }
  }

  private setStatus(nextStatus: LiveConnectionStatus): void {
    if (this.status === nextStatus) {
      return;
    }
    this.status = nextStatus;
    this.callbacks.onStatusChange(nextStatus);
  }
}

async function extractErrorDetail(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (isRecord(body)) {
      if (typeof body.detail === "string" && body.detail.trim().length > 0) {
        return body.detail;
      }
      if (Array.isArray(body.detail) && body.detail.length > 0) {
        const messages = body.detail.map((entry) => {
          if (isRecord(entry) && typeof entry.msg === "string") {
            return entry.msg;
          }
          return typeof entry === "string" ? entry : JSON.stringify(entry);
        });
        return messages.join("; ");
      }
      if (typeof body.message === "string" && body.message.trim().length > 0) {
        return body.message;
      }
      if (typeof body.error === "string" && body.error.trim().length > 0) {
        return body.error;
      }
    }
  } catch {
    // Fall through to status text when body is not JSON.
  }
  const suffix = response.statusText ? ` ${response.statusText}` : "";
  return `HTTP ${response.status}${suffix}`;
}

export async function startLiveRunRequest(
  apiBase: string,
  options?: { readonly caseId?: string | null },
): Promise<StartLiveRunResponse> {
  const payload: Record<string, unknown> = { mode: "runner" };
  if (options?.caseId && options.caseId.trim().length > 0) {
    payload.case_id = options.caseId.trim();
  }

  const response = await fetch(`${normalizeApiBase(apiBase)}/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new LiveApiError(response.status, await extractErrorDetail(response));
  }

  const data: unknown = await response.json();
  if (
    !isRecord(data) ||
    typeof data.run_id !== "string" ||
    typeof data.events_url !== "string"
  ) {
    throw new LiveApiError(response.status, "Invalid response from live run start endpoint.");
  }

  return data as unknown as StartLiveRunResponse;
}

export async function submitHitlResumeRequest(
  apiBase: string,
  runId: string,
  payload: HitlResumeRequest,
): Promise<HitlResumeResponse> {
  const response = await fetch(
    `${normalizeApiBase(apiBase)}/runs/${encodeURIComponent(runId)}/resume`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );

  if (!response.ok) {
    throw new LiveApiError(response.status, await extractErrorDetail(response));
  }

  const data: unknown = await response.json();
  if (!isRecord(data) || typeof data.run_id !== "string") {
    throw new LiveApiError(response.status, "Invalid response from HITL resume endpoint.");
  }

  return data as unknown as HitlResumeResponse;
}
