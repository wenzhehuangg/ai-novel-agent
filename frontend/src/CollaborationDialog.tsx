import { useEffect, useRef, useState } from "react";
import { ChevronRight, X } from "lucide-react";
import { diffLines } from "diff";
import { api, type Entity } from "./api";
import type { components } from "./generated/api";
import { MarkdownContent } from "./MarkdownContent";
import { WritingFields } from "./WritingFields";

type Schema = components["schemas"];
type Content = Schema["RevisionContent"];
type Turn = Schema["DiscussionTurn"];
type Evidence = Schema["LocatedText"];
type Plan = Schema["CollaborationPlan"];
type Change = Schema["PlanChange"];
export type CollaborationStart = {
  focusId?: string;
  turns?: Turn[];
  instruction?: string;
};
type Review = {
  planId: string;
  selected: string[];
  edits: Record<string, Content>;
};
type SessionDraft = {
  turns: Turn[];
  evidence: Record<number, Evidence[]>;
  instruction: string;
  review?: Review;
};
const emptyDraft: SessionDraft = { turns: [], evidence: {}, instruction: "" };
const kinds: Record<Entity["kind"], string> = {
  idea: "创意",
  world: "设定",
  character: "人物",
  style: "文风",
  book: "总纲",
  volume: "卷纲",
  arc: "故事弧",
  chapter: "细纲",
  scene: "场景",
  manuscript: "正文",
  state: "章后状态",
};

function localDraft(key: string): SessionDraft {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "null") ?? emptyDraft;
  } catch {
    return emptyDraft;
  }
}

function initialReview(plan: Plan): Review {
  return {
    planId: plan.id,
    edits: {},
    selected: plan.changes
      .filter((row) => !row.finalized)
      .map((row) => row.entry_id),
  };
}

function ChangeDetails({
  change,
  value,
  onChange,
}: {
  change: Change;
  value: Content;
  onChange: (next: Content) => void;
}) {
  const fields = change.fields ?? {};
  const changedFields = Object.entries(fields).filter(
    ([key]) => value.modules?.[key] !== change.before.modules?.[key],
  );
  const textDiff =
    value.body !== change.before.body
      ? diffLines(change.before.body, value.body, { maxEditLength: 4000 })
      : [];
  return (
    <>
      <h3>{change.before.title}</h3>
      <MarkdownContent text={change.reason} />
      {change.finalized && (
        <p className="danger-text">此条正文已定稿。改动正文后需要重新定稿。</p>
      )}
      {changedFields.length > 0 && (
        <dl className="collab-field-diff">
          {changedFields.map(([key, label]) => (
            <div key={key}>
              <dt>{label}</dt>
              <dd>
                <div>
                  <strong>修改前</strong>
                  <MarkdownContent
                    text={String(change.before.modules?.[key] ?? "") || "空"}
                  />
                </div>
                <div>
                  <strong>修改后</strong>
                  <MarkdownContent
                    text={String(value.modules?.[key] ?? "") || "空"}
                  />
                </div>
              </dd>
            </div>
          ))}
        </dl>
      )}
      {value.chapter_count !== change.before.chapter_count && (
        <p>
          计划章数由 {change.before.chapter_count ?? "未设置"} 调整为{" "}
          {value.chapter_count ?? "未设置"}
        </p>
      )}
      {value.body !== change.before.body && (
        <div className="collab-field-diff">
          <h4>{Object.keys(fields).length ? "补充内容差异" : "正文差异"}</h4>
          {(textDiff ?? [])
            .filter((part) => part.added || part.removed)
            .map((part, i) => (
              <div
                className={part.added ? "collab-added" : "collab-removed"}
                key={i}
              >
                <strong>{part.added ? "加入" : "移除"}</strong>
                <MarkdownContent text={part.value} />
              </div>
            ))}
          {!textDiff && <p>改动较长，可在下方查看和编辑完整提案。</p>}
        </div>
      )}
      <details className="collab-edit">
        <summary>手动编辑这一条</summary>
        <label>
          提案标题
          <input
            value={value.title}
            maxLength={300}
            onChange={(e) => onChange({ ...value, title: e.target.value })}
          />
        </label>
        {value.modules && (
          <WritingFields
            fields={fields}
            values={value.modules}
            onChange={(key, next) =>
              onChange({ ...value, modules: { ...value.modules, [key]: next } })
            }
          />
        )}
        {change.kind === "arc" && (
          <label>
            计划章数
            <input
              type="number"
              min={1}
              max={100}
              value={value.chapter_count ?? ""}
              onChange={(e) =>
                onChange({
                  ...value,
                  chapter_count: e.target.value ? Number(e.target.value) : null,
                })
              }
            />
          </label>
        )}
        <label>
          {value.modules ? "提案补充内容" : "提案文本"}
          <textarea
            rows={8}
            value={value.body}
            onChange={(e) => onChange({ ...value, body: e.target.value })}
          />
        </label>
      </details>
    </>
  );
}

export function CollaborationDialog({
  projectId,
  projectTitle,
  provider,
  items,
  start,
  runId,
  drafts = [],
  draftStage,
  canApply,
  onApply,
  onVisit,
  onClose,
}: {
  projectId: string;
  projectTitle?: string;
  provider: "mock" | "compatible";
  items: Pick<Entity, "id" | "title" | "body">[];
  start: CollaborationStart;
  runId?: string;
  drafts?: Schema["DraftEntry"][];
  draftStage?: number;
  canApply?: () => boolean;
  onApply: (result: Schema["ApplyCollaborationResult"]) => void | Promise<void>;
  onVisit?: (id: string) => void;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const chat = useRef<HTMLOListElement>(null);
  const storageKey =
    "novel:collaboration:" + projectId + ":" + (runId ?? "saved");
  const [session, setSession] = useState<SessionDraft>(() => {
    const saved = localDraft(storageKey);
    return {
      ...saved,
      ...(start.turns?.length
        ? { turns: start.turns.slice(-24), evidence: {} }
        : {}),
      ...(start.instruction?.trim() ? { instruction: start.instruction } : {}),
    };
  });
  const [focusId, setFocusId] = useState(start.focusId ?? "");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [screen, setScreen] = useState<"discussion" | "plan">("discussion");
  const [detailId, setDetailId] = useState<string | null>(null);
  const [reference, setReference] = useState<Evidence | null>(null);
  const [rewrite, setRewrite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>("正在读取联动提案…");
  const endpoint = "/projects/" + projectId + "/collaboration";
  const byId = new Map<string, { title: string; body: string }>([
    ...items.map((row) => [row.id, row] as const),
    ...drafts.map((row) => [row.key, row] as const),
  ]);
  const title = (id: string) =>
    byId.get(id)?.title ??
    plan?.changes.find((row) => row.entry_id === id)?.before.title ??
    "相关条目";
  const selected = session.review?.selected ?? [];
  const edits = session.review?.edits ?? {};
  const detail = plan?.changes.find((row) => row.entry_id === detailId);
  const missing =
    plan?.changes
      .filter((row) => selected.includes(row.entry_id))
      .flatMap((row) =>
        (row.requires ?? [])
          .filter((id) => !selected.includes(id))
          .map(
            (id) =>
              "「" + row.before.title + "」依赖「" + title(id) + "」中的修改。",
          ),
      ) ?? [];

  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal();
    let stopped = false;
    api<Plan | null>(
      endpoint + (runId ? "?run_id=" + encodeURIComponent(runId) : ""),
    )
      .then((row) => {
        if (stopped || !row) return;
        setPlan(row);
        setSession((value) => ({
          ...value,
          review:
            value.review?.planId === row.id ? value.review : initialReview(row),
        }));
      })
      .catch((cause: Error) => {
        if (!stopped) setError(cause.message);
      })
      .finally(() => {
        if (!stopped) setBusy(null);
      });
    return () => {
      stopped = true;
    };
  }, [endpoint, runId]);

  useEffect(() => {
    try {
      localStorage.setItem(storageKey, JSON.stringify(session));
    } catch {
      // The server retains the proposal if browser storage is full.
    }
  }, [storageKey, session]);

  useEffect(() => {
    if (chat.current) chat.current.scrollTop = chat.current.scrollHeight;
  }, [session.turns.length, screen]);

  function updateReview(next: Partial<Review>) {
    setSession((value) =>
      value.review ? { ...value, review: { ...value.review, ...next } } : value,
    );
  }

  async function submit(action: "discuss" | "propose" | "rewrite") {
    const instruction = (
      action === "rewrite" ? rewrite : session.instruction
    ).trim();
    if (
      busy ||
      (!instruction &&
        (action === "discuss" ||
          (!session.turns.length && action !== "rewrite")))
    )
      return;
    setBusy(
      action === "discuss" ? "正在查阅资料并回复…" : "正在整理修改与关联条目…",
    );
    setError("");
    try {
      const result = await api<Schema["CollaborationResult"]>(
        endpoint,
        "POST",
        {
          action,
          instruction,
          discussion: session.turns.slice(-24),
          provider,
          focus_id: focusId || null,
          run_id: runId,
          drafts,
          draft_stage: draftStage ?? 0,
          plan_id: action === "rewrite" ? plan?.id : undefined,
          rewrite_id: action === "rewrite" ? detailId : undefined,
          current_edit:
            action === "rewrite" && detail
              ? (edits[detail.entry_id] ?? detail.after)
              : undefined,
        } satisfies Schema["CollaborationRequest"],
      );
      if (result.discussion) {
        const answer = result.discussion;
        setSession((value) => ({
          ...value,
          instruction: "",
          turns: [
            ...value.turns,
            { role: "user", content: instruction },
            { role: "assistant", content: answer.reply },
          ],
          evidence: {
            ...value.evidence,
            [value.turns.length + 1]: answer.evidence ?? [],
          },
        }));
      }
      if (result.plan) {
        const next = result.plan;
        setPlan(next);
        setSession((value) => ({
          ...value,
          turns:
            action === "propose" && instruction
              ? [...value.turns, { role: "user", content: instruction }]
              : value.turns,
          instruction: action === "propose" ? "" : value.instruction,
          review:
            action === "rewrite"
              ? {
                  planId: next.id,
                  selected: value.review?.selected ?? [],
                  edits: Object.fromEntries(
                    Object.entries(value.review?.edits ?? {}).filter(
                      ([id]) => id !== detailId,
                    ),
                  ),
                }
              : initialReview(next),
        }));
        setRewrite("");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "请求失败，可以重试。");
    } finally {
      setBusy(null);
    }
  }

  async function apply() {
    if (!plan || busy || !selected.length || canApply?.() === false) return;
    setBusy("正在保存所选条目…");
    setError("");
    try {
      const result = await api<Schema["ApplyCollaborationResult"]>(
        endpoint + "/apply",
        "POST",
        {
          plan_id: plan.id,
          run_id: runId,
          drafts,
          selection: plan.changes
            .filter((row) => selected.includes(row.entry_id))
            .map((row) => ({
              entry_id: row.entry_id,
              content: edits[row.entry_id] ?? row.after,
              confirm_finalized: row.finalized,
            })),
        } satisfies Schema["ApplyCollaboration"],
      );
      setPlan(result.plan);
      setDetailId(null);
      await onApply(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存失败，可以重试。");
    } finally {
      setBusy(null);
    }
  }

  return (
    <dialog
      className="draft-dialog collab-dialog"
      ref={ref}
      aria-label="AI 联动修改"
      onCancel={(event) => {
        event.preventDefault();
        if (busy) return;
        if (reference) setReference(null);
        else if (detailId) setDetailId(null);
        else if (screen === "plan") setScreen("discussion");
        else onClose();
      }}
    >
      <header>
        <div>
          <h2>AI 联动修改</h2>
          {runId ? (
            <p className="muted">当前批次待审草案</p>
          ) : (
            projectTitle && <p className="muted">{projectTitle}</p>
          )}
        </div>
        <button
          className="icon-btn"
          aria-label="关闭联动修改"
          disabled={!!busy}
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </header>
      <div className="draft-dialog-body collab-body" aria-busy={!!busy}>
        {reference ? (
          <>
            <button className="secondary" onClick={() => setReference(null)}>
              返回讨论
            </button>
            <h3>{title(reference.entry_id)}</h3>
            <MarkdownContent text={reference.quote} />
            {onVisit && byId.has(reference.entry_id) && (
              <button
                className="secondary"
                onClick={() => onVisit(reference.entry_id)}
              >
                打开条目
              </button>
            )}
          </>
        ) : screen === "discussion" ? (
          <>
            {focusId && (
              <button
                className="collab-focus"
                aria-label="移除当前参考"
                onClick={() => setFocusId("")}
              >
                当前参考 · {title(focusId)} <X size={14} />
              </button>
            )}
            {session.turns.length > 0 && (
              <ol
                ref={chat}
                className="revision-turns"
                role="log"
                aria-label="联动讨论记录"
              >
                {session.turns.map((turn, index) => (
                  <li key={index} data-role={turn.role}>
                    <strong>{turn.role === "user" ? "你" : "创作助手"}</strong>
                    {turn.role === "assistant" ? (
                      <MarkdownContent text={turn.content} />
                    ) : (
                      <p>{turn.content}</p>
                    )}
                    {(session.evidence[index] ?? []).map((quote, i) => (
                      <button
                        key={i}
                        className="text-btn"
                        onClick={() => setReference(quote)}
                      >
                        {title(quote.entry_id)} <ChevronRight size={14} />
                      </button>
                    ))}
                  </li>
                ))}
              </ol>
            )}
            <label>
              想调整什么
              <textarea
                aria-label="想调整什么"
                rows={4}
                maxLength={5000}
                value={session.instruction}
                onChange={(e) =>
                  setSession((value) => ({
                    ...value,
                    instruction: e.target.value,
                  }))
                }
                placeholder="例如，鬼面决定帮主角的那一段，我读起来觉得有点突然。"
              />
            </label>
            <div className="button-row">
              <button
                className="primary"
                disabled={!!busy || !session.instruction.trim()}
                onClick={() => void submit("discuss")}
              >
                发送
              </button>
              <button
                className="secondary"
                disabled={
                  !!busy ||
                  (!session.instruction.trim() && !session.turns.length)
                }
                onClick={() => void submit("propose")}
              >
                生成联动提案
              </button>
              {session.turns.length > 0 && (
                <button
                  className="text-btn"
                  disabled={!!busy}
                  onClick={() =>
                    setSession((value) => ({
                      ...value,
                      turns: [],
                      evidence: {},
                      instruction: "",
                    }))
                  }
                >
                  清空讨论
                </button>
              )}
            </div>
            {plan && (
              <div className="collab-plan-card">
                <MarkdownContent text={plan.summary} />
                <span className="muted">
                  {plan.applied_ids?.length
                    ? "已应用 " + plan.applied_ids.length + " 个条目"
                    : "建议修改 " + plan.changes.length + " 个条目"}
                </span>
                <button className="secondary" onClick={() => setScreen("plan")}>
                  {plan.applied_ids?.length ? "查看修改结果" : "查看提案"}
                </button>
              </div>
            )}
          </>
        ) : plan?.applied_ids?.length ? (
          <>
            <h3>
              {runId ? "已更新待审草案" : "修改已保存到项目"} ·{" "}
              {plan.applied_ids.length} 个条目
            </h3>
            <ul className="collab-list">
              {plan.changes
                .filter((row) => plan.applied_ids?.includes(row.entry_id))
                .map((row) => (
                  <li key={row.entry_id}>
                    <span>
                      {kinds[row.kind]} · {row.after.title}
                    </span>
                    {onVisit && (
                      <button
                        className="secondary"
                        onClick={() => onVisit(row.entry_id)}
                      >
                        打开条目
                      </button>
                    )}
                  </li>
                ))}
            </ul>
            <button
              className="secondary"
              onClick={() => setScreen("discussion")}
            >
              返回讨论
            </button>
          </>
        ) : detail ? (
          <>
            <button
              className="secondary"
              onClick={() => {
                setDetailId(null);
                setRewrite("");
              }}
            >
              返回提案
            </button>
            <ChangeDetails
              change={detail}
              value={edits[detail.entry_id] ?? detail.after}
              onChange={(value) =>
                updateReview({ edits: { ...edits, [detail.entry_id]: value } })
              }
            />
            <label>
              这一条再怎么改
              <textarea
                rows={2}
                value={rewrite}
                maxLength={5000}
                onChange={(e) => setRewrite(e.target.value)}
              />
            </label>
            <button
              className="secondary"
              disabled={!!busy}
              onClick={() => void submit("rewrite")}
            >
              让 AI 只重拟这一条
            </button>
          </>
        ) : (
          plan && (
            <>
              <button
                className="secondary"
                onClick={() => setScreen("discussion")}
              >
                返回讨论
              </button>
              <MarkdownContent text={plan.summary} />
              <ul className="collab-list" aria-label="联动提案条目">
                {plan.changes.map((row) => (
                  <li key={row.entry_id}>
                    <label>
                      <input
                        type="checkbox"
                        aria-label={"应用 " + row.before.title}
                        checked={selected.includes(row.entry_id)}
                        onChange={(e) =>
                          updateReview({
                            selected: e.target.checked
                              ? [...selected, row.entry_id]
                              : selected.filter((id) => id !== row.entry_id),
                          })
                        }
                      />
                      <span>
                        {kinds[row.kind]} · {row.before.title}
                        {row.finalized ? " · 已定稿" : ""}
                      </span>
                    </label>
                    <button
                      className="text-btn"
                      onClick={() => setDetailId(row.entry_id)}
                    >
                      查看差异 <ChevronRight size={14} />
                    </button>
                    <div className="muted">
                      <MarkdownContent text={row.reason} />
                    </div>
                  </li>
                ))}
              </ul>
              {plan.notes?.map((note, i) => (
                <MarkdownContent key={i} text={note} />
              ))}
              {missing.length > 0 && (
                <div className="collab-warning" role="status">
                  {missing.map((line) => (
                    <p key={line}>{line}</p>
                  ))}
                </div>
              )}
            </>
          )
        )}
        {error && (
          <p role="alert" className="danger-text">
            {error}
          </p>
        )}
        {busy && (
          <p role="status" className="muted">
            {busy}
          </p>
        )}
      </div>
      {screen === "plan" && !detail && plan && !plan.applied_ids?.length && (
        <footer className="button-row">
          <button
            className="primary"
            disabled={!!busy || selected.length === 0}
            onClick={() => void apply()}
          >
            {runId
              ? "应用到所选草案"
              : "应用所选修改（" + selected.length + "）"}
          </button>
        </footer>
      )}
    </dialog>
  );
}
