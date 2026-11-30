export interface Project {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  current_version_id: string | null;
  files: Record<string, string>;
}

export interface ModelStatus {
  provider: string;
  model: string | null;
  configured: boolean;
}

export type FileOperation =
  | { tool: "create_file" | "update_file"; path: string; content: string }
  | { tool: "delete_file"; path: string }
  | { tool: "rename_file"; path: string; new_path: string };

export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) {
    super(message);
    this.name = "ApiError";
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

export async function responseError(response: Response): Promise<ApiError> {
  const payload: unknown = await response.json().catch(() => null);
  if (isRecord(payload) && isRecord(payload.error) && typeof payload.error.message === "string") {
    const code = typeof payload.error.code === "string" ? payload.error.code : undefined;
    return new ApiError(payload.error.message, response.status, code);
  }
  return new ApiError(`Request failed (${response.status}).`, response.status);
}

export async function apiRequest<T>(path: `/api/${string}`, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body) headers.set("Content-Type", "application/json");

  const response = await fetch(path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok) throw await responseError(response);
  const payload: unknown = await response.json().catch(() => null);
  if (payload === null) throw new ApiError("The server returned an invalid response.", response.status);
  return payload as T;
}

export function getSession(signal?: AbortSignal) {
  return apiRequest<{ id: string }>("/api/session", { signal });
}

export function getModelStatus(signal?: AbortSignal) {
  return apiRequest<ModelStatus>("/api/model", { signal });
}

export async function listProjects(signal?: AbortSignal): Promise<Project[]> {
  const response = await apiRequest<{ projects: Project[] }>("/api/projects", { signal });
  return response.projects;
}

export function projectPath(id: string): `/api/projects/${string}` {
  return `/api/projects/${encodeURIComponent(id)}`;
}

export function exportVersionPath(projectId: string, versionId: string) {
  return `${projectPath(projectId)}/versions/${encodeURIComponent(versionId)}/export`;
}

export function getProject(id: string, signal?: AbortSignal) {
  return apiRequest<Project>(projectPath(id), { signal });
}

export function createProject(name: string) {
  return apiRequest<Project>("/api/projects", { method: "POST", body: JSON.stringify({ name }) });
}

export function renameProject(id: string, name: string) {
  return apiRequest<Project>(projectPath(id), { method: "PATCH", body: JSON.stringify({ name }) });
}

export function saveProjectFiles(id: string, baseVersionId: string | null, operations: FileOperation[], signal: AbortSignal) {
  return apiRequest<Project>(`${projectPath(id)}/files`, {
    method: "POST",
    body: JSON.stringify({ base_version_id: baseVersionId, operations }),
    signal,
  });
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Could not reach Atoms Lite. Try again.";
}
