import { describe, expect, it } from "vitest";
import {
  validateCommandResponse,
  validateErrorResponse,
  validateEventEnvelope,
  validateEventsResponse,
  validateServicesResponse,
  validateSessionInfo,
  validateStreamEventMessage,
  validateStreamPingMessage,
} from "../api/generated/validators";
import { envelope, fixtures } from "./fixtures";

const clone = <T>(x: T): T => structuredClone(x);

describe("precompiled contract validators", () => {
  it("accept contract-shaped responses", () => {
    expect(validateSessionInfo(fixtures.session)).toBe(true);
    expect(validateEventsResponse(fixtures.events)).toBe(true);
    expect(validateServicesResponse(fixtures.services)).toBe(true);
    expect(validateCommandResponse(fixtures.command)).toBe(true);
    expect(validateErrorResponse(fixtures.error)).toBe(true);
    expect(validateStreamPingMessage(fixtures.ping)).toBe(true);
    expect(validateStreamEventMessage(fixtures.streamEvent)).toBe(true);
  });

  it("reject a response without meta.is_mock (demo labelling is mandatory)", () => {
    const bad = clone(fixtures.events) as { meta: Record<string, unknown> };
    delete bad.meta.is_mock;
    expect(validateEventsResponse(bad)).toBe(false);
  });

  it("reject a stream event claiming to be mock data", () => {
    expect(validateStreamEventMessage({ ...fixtures.streamEvent, is_mock: true })).toBe(false);
  });

  it("reject unknown fields, bad ids, naive timestamps and unknown event types", () => {
    expect(validateEventEnvelope({ ...envelope(1), extra: 1 })).toBe(false);
    expect(validateEventEnvelope({ ...envelope(1), event_id: "not-a-ulid" })).toBe(false);
    expect(validateEventEnvelope({ ...envelope(1), occurred_at: "2026-12-10T08:00:00" })).toBe(false);
    expect(validateEventEnvelope({ ...envelope(1), type: "SET_MODE_LIVE" })).toBe(false);
  });

  it("type ErrorInfo.retryable as boolean", () => {
    const error = { category: "NETWORK", code: null, message: "timeout", retryable: true };
    expect(validateEventEnvelope(envelope(1, { outcome: "ERROR", error }))).toBe(true);
    expect(validateEventEnvelope(envelope(1, { outcome: "ERROR", error: { ...error, retryable: "yes" } }))).toBe(false);
  });

  it("only allow the four operator commands plus pause/resume", () => {
    const flatten = clone(fixtures.command) as { data: Record<string, unknown> };
    flatten.data.command = "FLATTEN_ALL";
    expect(validateCommandResponse(flatten)).toBe(false);
  });
});
