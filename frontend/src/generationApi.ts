import { apiRequest, projectPath, responseError, type FileOperation } from "./api";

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
  awaiting_preview: "Checking the candidate in Sandpack",
  repairing: "Repairing preview error",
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
  plan: { goal: string; steps: string[]; read_files: string[] } | null;
  activity: AgentActivity[];
  candidate_id: string | null;
  preview_diagnostic: PreviewDiagnostic | null;
  repair_count: number;
  manual_repair: boolean;
  failed_candidate: boolean;
}

export interface AgentActivity {
  tool: "list_files" | "read_file" | "create_file" | "update_file" | "delete_file" | "rename_file";
  timestamp: string;
  path: string | null;
  new_path: string | null;
  count: number | null;
}

export interface PreviewDiagnostic {
  kind: "compile" | "runtime" | "unavailable";
  message: string;
  path: string | null;
}

export type PreviewOutcome = { outcome: "compiled" } | { outcome: "error"; diagnostic: PreviewDiagnostic };

export interface PreviewCandidate {
  id: string;
  base_version_id: string | null;
  files: Record<string, string>;
  repair_count: number;
}

export type RepairRequest = { base_version_id: string | null } & (
  { operations: FileOperation[]; diagnostic: PreviewDiagnostic } | { failed_run_id: string }
);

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

export function getPreviewCandidate(projectId: string, runId: string, signal: AbortSignal) {
  return apiRequest<PreviewCandidate>(`${projectPath(projectId)}/runs/${encodeURIComponent(runId)}/candidate`, { signal });
}

export function reportPreview(projectId: string, runId: string, candidateId: string, result: PreviewOutcome, signal: AbortSignal) {
  return apiRequest<GenerationRun>(`${projectPath(projectId)}/runs/${encodeURIComponent(runId)}/preview`, {
    method: "POST",
    signal,
    body: JSON.stringify({ candidate_id: candidateId, ...result }),
  });
}

function parseRun(frame: string, projectId: string): GenerationRun | null {
  const fields = frame.split(/\r?\n/);
  const event = fields.find((line) => line.startsWith("event:"))?.slice(6).trim();
  if (event !== "stage" && event !== "complete" && event !== "failed" && event !== "preview") return null;
  const data = fields.filter((line) => line.startsWith("data:")).map((line) => line.slice(5)).join("\n");
  const run = JSON.parse(data) as GenerationRun | null;
  if (
    !run ||
    run.project_id !== projectId ||
    typeof run.id !== "string" ||
    !Object.hasOwn(stageLabels, run.status) ||
    (event === "complete" && run.status !== "ready") ||
    (event === "failed" && run.status !== "failed") ||
    (event === "preview" && (run.status !== "awaiting_preview" || !run.candidate_id)) ||
    (event === "stage" && !isPending(run))
  ) {
    throw new Error("Invalid generation progress event.");
  }
  return run;
}

type GenerationRequest = { user_message: string; mode: "create" | "modify"; workspace: true; base_version_id: string | null };

export function streamGeneration(id: string, request: GenerationRequest, onRun: (run: GenerationRun) => void) {
  return streamRun(id, "generate", request, onRun);
}

export function streamRepair(id: string, request: RepairRequest, onRun: (run: GenerationRun) => void) {
  return streamRun(id, "repair", request, onRun);
}

async function streamRun(
  id: string,
  endpoint: "generate" | "repair",
  request: GenerationRequest | RepairRequest,
  onRun: (run: GenerationRun) => void,
): Promise<void> {
  const response = await fetch(`${projectPath(id)}/${endpoint}`, {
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
        if (!isPending(run) || run.status === "awaiting_preview") return;
      }
      if (buffer.length > 128 * 1024) throw new Error("Generation progress exceeded the response limit.");
    }
    throw new Error("Generation progress ended before a terminal event.");
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
