import type { components } from "./generated/api";
export type Entity = components["schemas"]["Entity"];
export type EntityInput = components["schemas"]["EntityInput"];
export type TaskInput = components["schemas"]["TaskInput"];
export type Kind = Entity["kind"];
export type Project = {
  id: string;
  title: string;
  archived: boolean;
  created_at: string;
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
};
export type Proposal = {
  id: string;
  status: string;
  payload: {
    candidate: { title: string; body: string };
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
};
export type Session = {
  token: string;
  version: string;
  tasks: Record<string, string>;
  provider: { base_url: string; model: string; configured: boolean };
};
let token = "";
export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const response = await fetch("/api" + path, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(method === "GET" ? {} : { "X-Workbench-Token": token }),
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!response.ok) {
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
