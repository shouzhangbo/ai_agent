import WebSocket from "ws";

const URL =
  process.env.CONNECTOR_URL ??
  "ws://localhost:8100/v1/devices/connect?token=dev:tenant-1:dev-1";
const HEARTBEAT_MS = 15_000;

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

const outbox = new Map<string, Envelope>();
const pending = new Set<string>();

function envelope(type: string, payload: unknown, requestId?: string): Envelope {
  return {
    schemaVersion: 1,
    protocolVersion: "1.0",
    type,
    messageId: `msg_${Math.random().toString(36).slice(2)}`,
    requestId: requestId ?? null,
    executionId: null,
    deviceId: null,
    epoch: null,
    traceId: Math.random().toString(16).slice(2),
    ts: new Date().toISOString(),
    payload,
  };
}

function handleToolCall(ws: WebSocket, message: Envelope): void {
  const requestId = message.requestId ?? "";
  const payload = message.payload as { tool?: string; args?: Record<string, unknown> };
  pending.add(requestId);

  const result =
    payload.tool === "echo"
      ? { status: "ok", summary: { text: `echo: ${String(payload.args?.query ?? "")}` } }
      : { status: "denied", error: { code: "TOOL_NOT_ALLOWED", retryable: false } };

  const reply = envelope("tool_result", result, requestId);
  outbox.set(requestId, reply);
  ws.send(JSON.stringify(reply));
  outbox.delete(requestId);
  pending.delete(requestId);
}

function connect(): void {
  const ws = new WebSocket(URL);

  ws.on("open", () => {
    ws.send(
      JSON.stringify(
        envelope("register", {
          deviceName: "ts-connector",
          os: process.platform,
          connectorVersion: "0.1.0",
          protocolVersion: "1.0",
          tools: [
            {
              name: "echo",
              readOnly: true,
              requireApproval: false,
              fingerprint: "sha256:echo",
            },
          ],
          pendingRequestIds: [...outbox.keys()],
        }),
      ),
    );

    const timer = setInterval(() => {
      ws.send(
        JSON.stringify(
          envelope("heartbeat", { activeRequestIds: [...pending] }),
        ),
      );
    }, HEARTBEAT_MS);
    ws.on("close", () => clearInterval(timer));
  });

  ws.on("message", (raw) => {
    const message = JSON.parse(raw.toString()) as Envelope;
    if (message.type === "tool_call") {
      handleToolCall(ws, message);
    } else if (message.type === "register_ack") {
      const payload = message.payload as {
        resume?: { requestId: string; action: string }[];
      };
      for (const item of payload.resume ?? []) {
        if (item.action === "resend_result" && outbox.has(item.requestId)) {
          ws.send(JSON.stringify(outbox.get(item.requestId)));
        }
      }
    }
  });

  ws.on("close", () => setTimeout(connect, 2_000));
  ws.on("error", () => undefined);
}

connect();
