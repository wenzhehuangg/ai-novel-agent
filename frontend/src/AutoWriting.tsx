import { useEffect, useState } from "react";
import { api, type Kind } from "./api";
import { GUIDE_STEPS } from "./ProjectGuide";

type GuideEntry = {
  key: string;
  kind: Kind;
  title: string;
  body: string;
  parent_ref: string | null;
  chapter_count: number | null;
};

export type WorkflowView = {
  workflow: {
    stage: number;
    concept: string;
    provider: "mock" | "compatible";
    paused: boolean;
    run_id: string | null;
    error: string | null;
    chapter_title: string | null;
    chapters_done: number;
    chapters_total: number;
    batch_done: number;
    batch_total: number;
    fine_checkpoint?: boolean;
    fine_remaining?: number;
    last_batch_seconds?: number | null;
  } | null;
  run?: {
    id: string;
    status: string;
    error: string | null;
    recovery_available?: boolean;
    entries?: GuideEntry[];
  } | null;
  accepted_ids?: string[];
};

const ACTIVE_RUNS = ["queued", "preparing", "running", "validating"];
export const workflowIsGenerating = (state: WorkflowView | null) =>
  !!state?.run && ACTIVE_RUNS.includes(state.run.status);
const ENTRY_LABELS: Partial<Record<Kind, string>> = {
  idea: "创意",
  world: "设定",
  character: "人物",
  book: "总纲",
  volume: "卷纲",
  arc: "故事弧",
  chapter: "章节细纲",
  scene: "场景",
  manuscript: "正文",
};

export function AutoWriting({
  projectId,
  step,
  view,
  visible,
  configured,
  onUpdate,
  onSettings,
}: {
  projectId: string;
  step: number;
  view: WorkflowView | null;
  visible: boolean;
  configured: boolean;
  onUpdate: (value: WorkflowView) => Promise<void>;
  onSettings: () => void;
}) {
  const [concept, setConcept] = useState("");
  const [provider, setProvider] = useState<"mock" | "compatible" | null>(null);
  const [feedback, setFeedback] = useState("");
  const [edits, setEdits] = useState<Record<string, Partial<GuideEntry>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const state = view?.workflow;
  const run = view?.run;
  const running = workflowIsGenerating(view);
  const pending = run?.status === "awaiting_review" && run.entries;
  const hasMoreFineOutline = (state?.fine_remaining ?? 0) > 0;
  const canContinueFineOutline =
    step === 4 && !!state?.fine_checkpoint && state.batch_done > 0 && !pending;
  const selectedProvider = provider || (configured ? "compatible" : "mock");
  const base = `/projects/${projectId}/workflow`;

  useEffect(() => {
    setFeedback("");
    setEdits({});
  }, [run?.id]);

  async function act(path: string, payload: unknown) {
    setBusy(true);
    setError("");
    try {
      await onUpdate(await api<WorkflowView>(base + path, "POST", payload));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "创作流程操作失败");
    } finally {
      setBusy(false);
    }
  }

  function control(
    action: "pause" | "resume" | "retry" | "stop" | "skip" | "recover",
  ) {
    void act("/control", { action, feedback, run_id: state?.run_id ?? null });
  }

  function edit(key: string, change: Partial<GuideEntry>) {
    setEdits((all) => ({ ...all, [key]: { ...all[key], ...change } }));
  }

  function confirm(nextStep: "manuscript" | "fine_outline" = "manuscript") {
    if (!pending) return;
    void act("/confirm", {
      run_id: run.id,
      entries: pending.map((entry) => ({ ...entry, ...edits[entry.key] })),
      next_step: nextStep,
    });
  }

  if (!visible || (state && state.stage !== step)) return null;
  if (!view) return <p className="muted auto-writing">正在读取创作进度…</p>;

  return (
    <section className="auto-writing" aria-label="AI 自动创作">
      {error && (
        <p className="danger-text" role="alert">
          {error}
        </p>
      )}
      {!state ? (
        <form
          className="auto-start"
          onSubmit={(event) => {
            event.preventDefault();
            void act("/start", {
              concept,
              stage: step,
              provider: selectedProvider,
            });
          }}
        >
          <h2>{step === 0 ? "从一个概念开始" : "从当前阶段开始"}</h2>
          <label>
            你的小说概念
            <textarea
              rows={6}
              value={concept}
              onChange={(event) => setConcept(event.target.value)}
              placeholder={
                step === 0
                  ? "例如：主角得到一个总出馊主意的修仙系统……"
                  : "可以留空，沿用项目里已有的创意。"
              }
              maxLength={12000}
            />
          </label>
          <label>
            生成模型
            <select
              value={selectedProvider}
              onChange={(event) =>
                setProvider(event.target.value as "mock" | "compatible")
              }
            >
              <option value="compatible" disabled={!configured}>
                兼容 API
              </option>
              <option value="mock">Mock 模拟模型</option>
            </select>
          </label>
          {!configured && (
            <button type="button" className="text-btn" onClick={onSettings}>
              配置模型 API
            </button>
          )}
          <button
            className="primary"
            disabled={busy || (step === 0 && !concept.trim())}
          >
            开始创作
          </button>
        </form>
      ) : (
        <>
          <div className="auto-heading">
            <div>
              <h2>{state.chapter_title || GUIDE_STEPS[step].title}</h2>
              {step === 5 && (
                <p className="muted">
                  已确认 {state.chapters_done} / {state.chapters_total} 章
                </p>
              )}
              {step === 4 && state.batch_total > 0 && (
                <p className="muted">
                  {state.fine_remaining != null && state.chapters_total > 0
                    ? `本轮已生成 ${state.chapters_done} / ${state.chapters_total} 章`
                    : `上次完成 ${state.batch_done} / ${state.batch_total} 批`}
                  {running &&
                    state.batch_done < state.batch_total &&
                    ` · 正在处理第 ${state.batch_done + 1} / ${state.batch_total} 批`}
                  {state.last_batch_seconds != null &&
                    ` · 上一批用时 ${state.last_batch_seconds} 秒`}
                </p>
              )}
              {state.paused && <p className="muted">自动推进已暂停</p>}
            </div>
            <div className="button-row">
              {state.paused ? (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => control("resume")}
                >
                  恢复自动推进
                </button>
              ) : (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => control("pause")}
                >
                  暂停自动推进
                </button>
              )}
              {running && (
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => control("stop")}
                >
                  停止本次生成
                </button>
              )}
            </div>
          </div>
          {running && <p role="status">AI 正在生成本阶段草案……</p>}
          {(run?.error || state.error) && (
            <p className="danger-text" role="alert">
              {run?.error || state.error}
            </p>
          )}
          {step === 4 &&
            ["failed", "cancelled", "interrupted"].includes(
              run?.status ?? "",
            ) &&
            state.batch_done > 0 &&
            !state.fine_checkpoint && (
              <p className="muted">
                上次运行未保存已完成批次。重试将从下一个缺少细纲的章节开始，本轮最多生成
                10 章。
              </p>
            )}
          {pending && (
            <>
              <p className="muted">
                {step === 4 && !state.paused
                  ? hasMoreFineOutline
                    ? "确认本轮细纲后，默认开始逐章写正文。写完已确认细纲对应的正文后，会回到下一轮细纲。"
                    : "确认本轮细纲后，会按顺序生成和审核已确认细纲对应的正文。"
                  : `这是一份待审草案。确认后保存下方条目${state.paused ? "。" : "并开始下一步。"}`}
              </p>
              <div className="auto-entry-list">
                {pending.map((original) => {
                  const entry = { ...original, ...edits[original.key] };
                  return (
                    <details
                      key={original.key}
                      open={pending.length <= 8 || undefined}
                    >
                      <summary>
                        {ENTRY_LABELS[entry.kind]} · {entry.title}
                      </summary>
                      <label>
                        草案标题
                        <input
                          value={entry.title}
                          onChange={(event) =>
                            edit(entry.key, { title: event.target.value })
                          }
                          maxLength={300}
                        />
                      </label>
                      <label>
                        草案内容
                        <textarea
                          rows={entry.kind === "manuscript" ? 16 : 5}
                          value={entry.body}
                          onChange={(event) =>
                            edit(entry.key, { body: event.target.value })
                          }
                        />
                      </label>
                      {step === 3 && entry.chapter_count !== null && (
                        <label>
                          计划章节数
                          <input
                            type="number"
                            min={1}
                            max={100}
                            value={entry.chapter_count}
                            onChange={(event) =>
                              edit(entry.key, {
                                chapter_count: Number(event.target.value),
                              })
                            }
                          />
                        </label>
                      )}
                    </details>
                  );
                })}
              </div>
            </>
          )}
          {!running && (
            <>
              <label>
                修改意见
                <textarea
                  rows={3}
                  value={feedback}
                  maxLength={8000}
                  onChange={(event) => setFeedback(event.target.value)}
                  placeholder="可选，例如：让主角的决定更主动一些。"
                />
              </label>
              <div className="button-row auto-actions">
                {run?.recovery_available && (
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() => control("recover")}
                  >
                    恢复已生成草案
                  </button>
                )}
                <button
                  className="secondary"
                  disabled={busy}
                  onClick={() => control("retry")}
                >
                  {pending
                    ? "重写本阶段草案"
                    : canContinueFineOutline && !feedback.trim()
                      ? "继续生成本轮细纲"
                      : "重试当前阶段"}
                </button>
                {step === 4 && pending && hasMoreFineOutline && (
                  <button
                    className="secondary"
                    disabled={busy}
                    onClick={() => confirm("fine_outline")}
                  >
                    {state.paused ? "确认并留在细纲" : "确认并继续细纲"}
                  </button>
                )}
                {pending && (
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() => confirm()}
                  >
                    {state.paused
                      ? "确认并保存"
                      : step === 4
                        ? "确认并开始正文"
                        : "确认并继续"}
                  </button>
                )}
                {step < 5 && (
                  <button
                    className="text-btn"
                    disabled={busy}
                    onClick={() => control("skip")}
                  >
                    {step === 4 ? "先写已确认的正文" : "跳过本阶段"}
                  </button>
                )}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
