import { apiRequest, projectPath, responseError } from "./api";

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export const stageLabels = {
  queued: "Queued",
  planning: "Preparing project context",
  generating: "Generating files",
  validating: "Validating files",
  persisting: "Saving version",
  ready: "Ready",
  failed: "Generation failed",
} as const;

export interface GenerationRun {
  id: string;
  project_id: string;
  status: keyof typeof stageLabels;
  version_id: string | null;
  error: { code: string; message: string } | null;
}

export function isPending(run: GenerationRun | null): boolean {
  return run !== null && run.status !== "ready" && run.status !== "failed";
}

export async function projectMessages(id: string, signal?: AbortSignal): Promise<Message[]> {
  const result = await apiRequest<{ messages: Message[] }>(`${projectPath(id)}/messages`, { signal });
  return result.messages;
}

export async function latestRun(id: string, signal?: AbortSignal): Promise<GenerationRun | null> {
  const result = await apiRequest<{ run: GenerationRun | null }>(`${projectPath(id)}/runs/latest`, { signal });
  return result.run;
}

function parseRun(frame: string, projectId: string): GenerationRun | null {
  const fields = frame.split(/\r?\n/);
  const event = fields.find((line) => line.startsWith("event:"))?.slice(6).trim();
  if (event !== "stage" && event !== "complete" && event !== "failed") return null;
  const data = fields.filter((line) => line.startsWith("data:")).map((line) => line.slice(5)).join("\n");
  const run = JSON.parse(data) as GenerationRun | null;
  if (
    !run ||
    run.project_id !== projectId ||
    typeof run.id !== "string" ||
    !Object.hasOwn(stageLabels, run.status) ||
    (event === "complete" && run.status !== "ready") ||
    (event === "failed" && run.status !== "failed") ||
    (event === "stage" && !isPending(run))
  ) {
    throw new Error("Invalid generation progress event.");
  }
  return run;
}

export async function streamGeneration(
  id: string,
  request: { user_message: string; mode: "create" | "modify" },
  onRun: (run: GenerationRun) => void,
): Promise<void> {
  const response = await fetch(`${projectPath(id)}/generate`, {
    method: "POST",
    credentials: "same-origin",
    headers: { Accept: "text/event-stream", "Content-Type": "application/json" },
    body: JSON.stringify(request),
    signal: AbortSignal.timeout(150_000),
  });
  if (!response.ok) throw await responseError(response);
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("Generation response did not contain a progress stream.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const frame of frames) {
        const run = parseRun(frame, id);
        if (!run) continue;
        onRun(run);
        if (!isPending(run)) return;
      }
      if (buffer.length > 128 * 1024) throw new Error("Generation progress exceeded the response limit.");
    }
    throw new Error("Generation progress ended before a terminal event.");
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
