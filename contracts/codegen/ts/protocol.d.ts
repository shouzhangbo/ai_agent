export type MessageType =
  | "register" | "register_ack" | "heartbeat" | "heartbeat_ack"
  | "tool_call" | "tool_result" | "approval_request" | "approval_result"
  | "event" | "cancel" | "cancel_ack" | "handoff_request" | "handoff_ack" | "error";

export interface Envelope<T = unknown> {
  schemaVersion: number;
  protocolVersion: string;
  type: MessageType;
  messageId: string;
  requestId?: string | null;
  executionId?: string | null;
  deviceId?: string | null;
  epoch?: number | null;
  traceId: string;
  ts: string;
  payload: T;
}

export interface RegisterTool {
  name: string;
  readOnly: boolean;
  requireApproval: boolean;
  fingerprint: string;
  schemaHash?: string;
}

export interface RegisterPayload {
  deviceName: string;
  os: string;
  connectorVersion: string;
  protocolVersion: string;
  tools: RegisterTool[];
  pendingRequestIds?: string[];
}

export interface RegisterAckPayload {
  deviceId: string;
  agreedProtocolVersion: string;
  policy: {
    allowedTools?: string[];
    approvalMode?: string;
    maxPayloadBytes?: number;
    heartbeatSec?: number;
  };
  serverTime: string;
  resume?: { requestId: string; action: "resend_result" | "retry_call" | "unknown" }[];
}

export interface HeartbeatPayload {
  activeRequestIds?: string[];
  load?: number;
}

export interface ToolCallPayload {
  tool: string;
  toolFingerprint: string;
  args: Record<string, unknown>;
  deadlineMs: number;
  idempotencyKey: string;
}

export type ToolResultStatus = "ok" | "error" | "denied" | "timeout" | "cancelled";

export interface ToolResultPayload {
  status: ToolResultStatus;
  summary?: Record<string, unknown>;
  truncated?: boolean;
  artifactRef?: string | null;
  durationMs?: number;
  error?: { code: string; message: string; retryable: boolean } | null;
}

export interface ApprovalRequestPayload {
  approvalId: string;
  requestId: string;
  tool: string;
  toolFingerprint: string;
  preview: Record<string, unknown>;
  expiresAt?: string;
}

export interface ApprovalResultPayload {
  approvalId: string;
  requestId: string;
  toolFingerprint: string;
  decision: "approve" | "deny";
  reason?: string | null;
}

export interface EventPayload {
  clientEventId: string;
  eventType: string;
  payload: Record<string, unknown>;
}

export interface CancelPayload {
  requestId: string;
  reason?: string | null;
}

export interface CancelAckPayload {
  requestId: string;
  status: "cancelled" | "already_done" | "not_found";
}

export interface HandoffRequestPayload {
  fromHost: "cloud" | "local";
  toHost: "cloud" | "local";
  fromEpoch: number;
  toEpoch: number;
  packageRef: string;
  packageSha256: string;
  quiesced: boolean;
  inflight?: string[];
}

export interface HandoffAckPayload {
  toEpoch: number;
  status: "accepted" | "rejected";
  reason?: string | null;
}

export interface ErrorPayload {
  code: string;
  message: string;
  retryable: boolean;
  details?: Record<string, unknown>;
}

export interface Evidence {
  step: string;
  ref: string;
  refType: "artifact" | "local" | "snapshot" | "memory";
  fetchable?: boolean;
}

export interface TaskPackage {
  schemaVersion: 1;
  executionId: string;
  traceId?: string;
  epoch: number;
  createdAt?: string;
  producer?: { hostType: "cloud" | "local"; deviceId?: string; connectorVersion?: string };
  goal: string;
  constraints?: string[];
  acceptance?: string[];
  plan: Record<string, unknown>;
  progress: { completed: string[]; current?: string | null; evidence?: Evidence[] };
  context?: Record<string, unknown>;
  memoryRefs?: string[];
  artifactRefs?: string[];
  approvals?: { approvalId: string; status: "approved" | "denied" | "expired"; toolFingerprint?: string }[];
}
