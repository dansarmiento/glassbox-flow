import type {
  ArtifactRole,
  ArtifactType,
  GlassboxArtifact,
  GlassboxMetadata,
  HitlAction,
} from "../../contracts/generated";

export type LensMode = "customer" | "developer";

export interface LiveHitlControls {
  readonly enabled: boolean;
  readonly isPausedAtGate: boolean;
  readonly submitting: boolean;
  readonly error: string | null;
  readonly onSubmitDecision: (action: HitlAction, operatorNote: string) => Promise<void>;
}

export interface ArtifactEnvelope {
  readonly artifact_id: string;
  readonly artifact_type: ArtifactType;
  readonly role: ArtifactRole;
  readonly business_caption: string;
  readonly dev_notes: string | null;
  readonly display_meta: Readonly<Record<string, string | number | boolean>>;
  readonly node_id: string;
  readonly iteration: number;
  readonly frame_index: number;
}

export interface ReconstructedStateContext {
  readonly before: Readonly<Record<string, unknown>> | null;
  readonly after: Readonly<Record<string, unknown>> | null;
  readonly error?: string | null;
}

export interface ArtifactRendererProps<T extends GlassboxArtifact = GlassboxArtifact> {
  readonly artifact: T;
  readonly envelope: ArtifactEnvelope;
  readonly metadata: GlassboxMetadata;
  readonly lens: LensMode;
  readonly activeLineageKey: string | null;
  readonly activeLineageValue: string | null;
  readonly focusedDocId?: string | null;
  readonly onSelectEvidenceRef?: (refId: string) => void;
  readonly reconstructedState?: ReconstructedStateContext;
  readonly liveHitl?: LiveHitlControls;
}
