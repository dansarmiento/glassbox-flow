import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { GlassboxAgUiEvent } from "../../../contracts/generated";
import type { LiveConnectionStatus } from "../../../store/liveSseAdapter";
import {
  createInitialReducerState,
  reduceEventsToFrames,
} from "../../../store/replayAdapter";
import { useGlassboxStore } from "../../../store/useGlassboxStore";
import { ScrubberBar } from "../ScrubberBar";

function makeFrames(count: number) {
  const events: GlassboxAgUiEvent[] = Array.from({ length: count }, (_, idx) => ({
    type: idx === 0 ? "RUN_STARTED" : "STEP_STARTED",
    stepName: `node_${idx}`,
    metadata: {
      glassbox: {
        schema_version: "glassbox.v1.1",
        repo_id: "databricks-hls-prior-auth-agent",
        node_id: `node_${idx}`,
        stage: idx === 0 ? "origin" : "agent",
        iteration: 1,
        emitted_at: `2026-12-24T00:00:0${idx}Z`,
        access_context: {
          auth_mode: "local_synthetic",
          principal_label: "clinical_reviewer_demo",
          has_token_present: true,
          fail_closed_enforced: true,
        },
      },
    },
  }));
  return reduceEventsToFrames(events);
}

afterEach(() => {
  cleanup();
  useGlassboxStore.setState({
    manifest: null,
    frames: [],
    reducerState: createInitialReducerState(),
    stepIndex: 0,
    lens: "customer",
    isPlaying: false,
    sessionMode: "replay",
    liveStatus: "idle",
    followLive: true,
  });
});

describe("ScrubberBar live controls", () => {
  it("omits live status badge and Follow Live button in Replay and Export modes", () => {
    const reduced = makeFrames(3);

    for (const mode of ["replay", "export"] as const) {
      cleanup();
      useGlassboxStore.setState({
        sessionMode: mode,
        frames: reduced.frames,
        reducerState: reduced,
        stepIndex: 2,
      });

      render(<ScrubberBar />);
      expect(screen.getByTestId("scrubber-bar")).toBeInTheDocument();
      expect(screen.queryByTestId("live-status-badge")).not.toBeInTheDocument();
      expect(screen.queryByTestId("scrubber-follow-live")).not.toBeInTheDocument();
    }
  });

  it("renders live status badge transitions across live, paused_hitl, completed, and reconnecting states", () => {
    const reduced = makeFrames(4);
    useGlassboxStore.setState({
      sessionMode: "live",
      frames: reduced.frames,
      reducerState: reduced,
      stepIndex: 3,
      followLive: true,
      liveStatus: "live",
    });

    const { rerender } = render(<ScrubberBar />);

    const expectedCases: readonly (readonly [LiveConnectionStatus, string])[] = [
      ["live", "LIVE"],
      ["paused_hitl", "PAUSED (HITL)"],
      ["resuming", "RESUMING"],
      ["reconnecting", "RECONNECTING"],
      ["completed", "COMPLETED"],
      ["error", "ERROR"],
      ["idle", "IDLE"],
    ];

    for (const [status, label] of expectedCases) {
      useGlassboxStore.setState({ liveStatus: status });
      rerender(<ScrubberBar />);

      const badge = screen.getByTestId("live-status-badge");
      expect(badge).toHaveAttribute("data-live-status", status);
      expect(badge).toHaveTextContent(label);
    }
  });

  it("toggles Follow Live, disengages on backward scrubbing, and snaps back to tail when Jump to Live is clicked", async () => {
    const user = userEvent.setup();
    const reduced = makeFrames(5);
    useGlassboxStore.setState({
      sessionMode: "live",
      frames: reduced.frames,
      reducerState: reduced,
      stepIndex: 4,
      followLive: true,
      liveStatus: "live",
    });

    render(<ScrubberBar />);

    const followBtn = screen.getByTestId("scrubber-follow-live");
    expect(followBtn).toHaveAttribute("data-following", "true");
    expect(followBtn).toHaveTextContent("Follow Live");
    expect(screen.getByTestId("scrubber-counter")).toHaveTextContent("Step 5 / 5");

    // Backward step disengages Follow Live
    await user.click(screen.getByTestId("scrubber-prev"));
    expect(useGlassboxStore.getState().stepIndex).toBe(3);
    expect(useGlassboxStore.getState().followLive).toBe(false);
    expect(screen.getByTestId("scrubber-follow-live")).toHaveAttribute(
      "data-following",
      "false",
    );
    expect(screen.getByTestId("scrubber-follow-live")).toHaveTextContent("Jump to Live");

    // Clicking "Jump to Live" snaps stepIndex to tail (4) and re-engages Follow Live
    await user.click(screen.getByTestId("scrubber-follow-live"));
    expect(useGlassboxStore.getState().stepIndex).toBe(4);
    expect(useGlassboxStore.getState().followLive).toBe(true);
    expect(screen.getByTestId("scrubber-follow-live")).toHaveAttribute(
      "data-following",
      "true",
    );
    expect(screen.getByTestId("scrubber-follow-live")).toHaveTextContent("Follow Live");

    // Clicking Follow Live while active pauses following without moving stepIndex
    await user.click(screen.getByTestId("scrubber-follow-live"));
    expect(useGlassboxStore.getState().followLive).toBe(false);
    expect(useGlassboxStore.getState().stepIndex).toBe(4);

    // Dragging slider to frame 1 keeps followLive false; dragging to tail re-engages followLive
    const slider = screen.getByTestId("scrubber-slider");
    fireEvent.change(slider, { target: { value: "1" } });
    expect(useGlassboxStore.getState().stepIndex).toBe(1);
    expect(useGlassboxStore.getState().followLive).toBe(false);

    fireEvent.change(slider, { target: { value: "4" } });
    expect(useGlassboxStore.getState().stepIndex).toBe(4);
    expect(useGlassboxStore.getState().followLive).toBe(true);
  });
});
