// Friendly aliases for the generated contract types.
import type {
  EventsResponseNS,
  HealthResponseNS,
  ServicesResponseNS,
  SettingsResponseNS,
  SystemStatusResponseNS,
} from "./generated/types";

export type EventEnvelope = EventsResponseNS.EventEnvelope;
export type Meta = EventsResponseNS.Meta;
export type ServiceView = ServicesResponseNS.ServiceView;
export type ProcessInfo = HealthResponseNS.ProcessInfo;
export type Check = HealthResponseNS.Check;
export type CredentialStatus = SettingsResponseNS.CredentialStatus;
export type ComponentStatus = SystemStatusResponseNS.ComponentStatus;
export type SystemStatus = SystemStatusResponseNS.SystemStatus;
