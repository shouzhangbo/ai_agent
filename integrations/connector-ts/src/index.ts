import { randomUUID } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import WebSocket from "ws";

const URL =
  process.env.CONNECTOR_URL ??
  "ws://localhost:8100/v1/devices/connect?token=dev:tenant-1:dev-1";
const STATE_FILE = process.env.CONNECTOR_STATE_FILE ?? ".connector-state.json";
const HEARTBEAT_MS = 15_000;
const RECONNECT_MS = 2_000;

type Envelope = {
  schemaVersion: number;
  protocolVersion: string;
  type: string;
  messageId: string;
  requestId?: string | null;
  executionId?: string | null;
  deviceId?: string | null;
  epoch?: number | null;
  traceId: string;
  ts: string;
  payload: unknown;
};

type ToolResult = {
  status: "ok" | "error" | "denied" | "timeout";
  summary?: Record<string, unknown>;
  artifactRef?: string;
  error?: { code: string; message?: string; retryable?: boolean };
};

type ToolHandler = (args: Record<string, unknown>) => Promise<ToolResult>;

type ToolDefinition = {
  name: string;
  readOnly: boolean;
  requireApproval: boolean;
  fingerprint: string;
  handler: ToolHandler;
};

type State = {
  outbox: Record<string, Envelope>;
  pendingCalls: Record<string, Envelope>;
};

const tools: Record<string, ToolDefinition> = {
  echo: {
    name: "echo",
    readOnly: true,
    requireApproval: false,
    fingerprint: "sha256:echo",
    handler: async (args) => ({
      status: "ok",
      summary: { text: `echo: ${String(args.query ?? "")}` },
    }),
  },
  "system.info": {
    name: "system.info",
    readOnly: true,
    requireApproval: false,
    fingerprint: "sha256:system.info",
    handler: async () => ({
      status: "ok",
      summary: {
        platform: process.platform,
        arch: process.arch,
        node: process.version,
      },
    }),
  },
};

function loadState(): State {
  try {
    const raw = JSON.parse(readFileSync(STATE_FILE, "utf8")) as State;
    return {
      outbox: raw.outbox ?? {},
      pendingCalls: raw.pendingCalls ?? {},
    };
  } catch {
    return { outbox: {}, pendingCalls: {} };
  }
}

const state = loadState();

function persist(): void {
  writeFileSync(STATE_FILE, JSON.stringify(state), "utf8");
}

function envelope(
  type: string,
  payload: unknown,
  options: Partial<Envelope> = {},
): Envelope {
  return {
    schemaVersion: 1,
    protocolVersion: "1.0",
    type,
    messageId: `msg_${randomUUID()}`,
    requestId: options.requestId ?? null,
    executionId: options.executionId ?? null,
    deviceId: options.deviceId ?? null,
    epoch: options.epoch ?? null,
    traceId: options.traceId ?? randomUUID(),
    ts: new Date().toISOString(),
    payload,
  };
}

async function executeTool(message: Envelope): Promise<Envelope> {
  const requestId = message.requestId ?? "";
  const payload = message.payload as {
    tool?: string;
    args?: Record<string, unknown>;
  };
  const tool = payload.tool ? tools[payload.tool] : undefined;
  let result: ToolResult;
  if (!tool) {
    result = {
      status: "denied",
      error: { code: "TOOL_NOT_ALLOWED", retryable: false },
    };
  } else {
    try {
      result = await tool.handler(payload.args ?? {});
    } catch (error) {
      result = {
        status: "error",
        error: {
          code: "TOOL_FAILED",
          message: error instanceof Error ? error.message : String(error),
          retryable: true,
        },
      };
    }
  }
  return envelope("tool_result", result, {
    requestId,
    executionId: message.executionId,
    deviceId: message.deviceId,
    epoch: message.epoch,
    traceId: message.traceId,
  });
}

function send(ws: WebSocket, message: Envelope): void {
  ws.send(JSON.stringify(message));
}

async function handleToolCall(ws: WebSocket, message: Envelope): Promise<void> {
  const requestId = message.requestId ?? "";
  if (!requestId) return;
  state.pendingCalls[requestId] = message;
  persist();
  const reply = await executeTool(message);
  state.outbox[requestId] = reply;
  persist();
  send(ws, reply);
  delete state.outbox[requestId];
  delete state.pendingCalls[requestId];
  persist();
}

function connect(): void {
  const ws = new WebSocket(URL);

  ws.on("open", () => {
    send(
      ws,
      envelope("register", {
        deviceName: process.env.CONNECTOR_NAME ?? "ts-connector",
        os: process.platform,
        connectorVersion: "0.2.0",
        protocolVersion: "1.0",
        tools: Object.values(tools).map((tool) => ({
          name: tool.name,
          readOnly: tool.readOnly,
          requireApproval: tool.requireApproval,
          fingerprint: tool.fingerprint,
        })),
        pendingRequestIds: Object.keys(state.outbox),
      }),
    );

    const timer = setInterval(() => {
      send(
        ws,
        envelope("heartbeat", {
          activeRequestIds: Object.keys(state.pendingCalls),
        }),
      );
    }, HEARTBEAT_MS);
    ws.on("close", () => clearInterval(timer));
  });

  ws.on("message", (raw) => {
    void (async () => {
      const message = JSON.parse(raw.toString()) as Envelope;
      if (message.type === "tool_call") {
        await handleToolCall(ws, message);
      } else if (message.type === "register_ack") {
        const payload = message.payload as {
          resume?: { requestId: string; action: string }[];
        };
        for (const item of payload.resume ?? []) {
          const cached = state.outbox[item.requestId];
          const pendingCall = state.pendingCalls[item.requestId];
          if (item.action === "resend_result" && cached) {
            send(ws, cached);
          } else if (item.action === "retry_call" && pendingCall) {
            await handleToolCall(ws, pendingCall);
          }
        }
      } else if (message.type === "cancel") {
        const requestId = message.requestId ?? "";
        delete state.pendingCalls[requestId];
        persist();
        send(
          ws,
          envelope("cancel_ack", { requestId }, { requestId, traceId: message.traceId }),
        );
      }
    })().catch(() => undefined);
  });

  ws.on("close", () => setTimeout(connect, RECONNECT_MS));
  ws.on("error", () => undefined);
}

connect();
