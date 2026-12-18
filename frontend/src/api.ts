import type { components } from "./generated/api";
import type { ModuleDefinitions } from "./WritingFields";
import {
  configureDebugReporting,
  reportBrowserError,
  type DebugSettings,
} from "./debug";
export type Entity = components["schemas"]["Entity"];
export type EntityInput = components["schemas"]["EntityInput"];
export type TaskInput = components["schemas"]["TaskInput"];
export type Kind = Entity["kind"];
export type Project = {
  id: string;
  title: string;
  archived: boolean;
  created_at: string;
  guide_step: number | null;
};
export type Flag = { target_id: string; source_id: string; reason: string };
export type Context = {
  messages: { role: string; content: string }[];
  refs: {
    id: string;
    revision: number;
    title: string;
    required: boolean;
    label: string;
  }[];
  omitted: { title: string; reason: string }[];
  estimated_input_tokens: number;
  reserved_output_tokens: number;
  estimate_method: string;
  proposal_fields?: Record<string, string>;
};
export type ProposalCandidate = {
  title: string;
  body: string;
  modules?: Record<string, string | number>;
};
export type Proposal = {
  id: string;
  status: string;
  payload: {
    candidate: ProposalCandidate;
    target_id: string;
    task: string;
    selection: [number, number] | null;
    base_revision: number;
  };
};
export type Run = {
  id: string;
  status: string;
  request: TaskInput;
  context: Context;
  output: string;
  error: string | null;
  proposals: Proposal[];
  usage: Record<string, unknown> | null;
  created_at: string;
  recoverable?: boolean;
  recovery_preview?: ProposalCandidate;
  output_preview?: ProposalCandidate;
  recovery_blocked?: string;
};
export type ProviderStatus = {
  base_url: string;
  model: string;
  configured: boolean;
  has_key: boolean;
  source: "environment" | "workbench" | "unreadable";
};
export type Session = {
  token: string;
  version: string;
  tasks: Record<string, string>;
  provider: ProviderStatus;
  debug: DebugSettings;
  writing_modules: ModuleDefinitions;
};
let token = "";
export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, {
      method,
      headers: {
        "Content-Type": "application/json",
        ...(method === "GET" ? {} : { "X-Workbench-Token": token }),
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
  } catch (err) {
    if (!path.startsWith("/debug/"))
      reportBrowserError("network", `${method} ${path.split("?")[0]} 连接失败`);
    throw err;
  }
  if (!response.ok) {
    if (
      [502, 503, 504].includes(response.status) &&
      !path.startsWith("/debug/")
    ) {
      reportBrowserError(
        "api-unavailable",
        `${method} ${path.split("?")[0]} · HTTP ${response.status}`,
      );
    }
    const error = await response
      .json()
      .catch(() => ({ detail: "服务暂时不可用" }));
    throw Object.assign(
      new Error(
        typeof error.detail === "string"
          ? error.detail
          : JSON.stringify(error.detail),
      ),
      { status: response.status },
    );
  }
  return response.json();
}
export async function session() {
  const value = await api<Session>("/session");
  token = value.token;
  configureDebugReporting(value.debug.enabled, token);
  return value;
}
export async function restoreBackup(file: File) {
  const response = await fetch("/api/restore", {
    method: "POST",
    headers: { "X-Workbench-Token": token },
    body: file,
  });
  const value = await response.json();
  if (!response.ok) throw new Error(value.detail);
  return value as Project;
}
export function input(entity: Entity): EntityInput {
  const { id, revision, updated_at, ...rest } = entity;
  return rest;
}
