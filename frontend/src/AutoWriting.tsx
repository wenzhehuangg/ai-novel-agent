import { useEffect, useState } from "react";
import { api, type Entity } from "./api";
import { DraftReview, type GuideEntry } from "./DraftReview";
import {
  ArcStateReview,
  CardChecklist,
  type CardRequirement,
  type CardReview,
} from "./CardChecklist";
import { GUIDE_STEPS } from "./ProjectGuide";
import {
  ChapterSettings,
  type ChapterOptions,
  type ModuleDefinitions,
} from "./WritingFields";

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
    rolling_outline?: boolean;
    arc_id?: string | null;
    arc_title?: string | null;
    volume_title?: string | null;
    return_note?: string | null;
    arc_boundary?: boolean;
    volume_card_review?: boolean;
    ending_arc?: boolean;
    outline_mode?: string | null;
    suggested_arc_id?: string | null;
    available_arcs?: { id: string; title: string; reference: boolean }[];
    awaiting_input?: boolean;
    can_plan_fine?: boolean;
    can_write_current?: boolean;
    reopen_arc?: { id: string; title: string };
    fine_next_arc?: boolean;
    fine_plan_arc_id?: string | null;
    fine_plan_title?: string | null;
    preview_return?: object;
    generation_options?: {
      feedback?: string;
      fine_count?: number;
      chapter_options?: ChapterOptions;
    };
    chapter_defaults?: ChapterOptions;
  } | null;
  run?: {
    id: string;
    status: string;
    error: string | null;
    recovery_available?: boolean;
    fine_count?: number | null;
    chapter_options?: ChapterOptions | null;
    feedback?: string;
    entries?: GuideEntry[];
    card_review?: CardReview;
  } | null;
  accepted_ids?: string[];
  updated_ids?: string[];
};

const ACTIVE_RUNS = ["queued", "preparing", "running", "validating"];
export const workflowIsGenerating = (state: WorkflowView | null) =>
  !!state?.run && ACTIVE_RUNS.includes(state.run.status);
export function AutoWriting({
  projectId,
  step,
  view,
  visible,
  configured,
  moduleFields,
  savedEntries,
  onUpdate,
  onSettings,
}: {
  projectId: string;
  step: number;
  view: WorkflowView | null;
  visible: boolean;
  configured: boolean;
  moduleFields: ModuleDefinitions;
  savedEntries: Entity[];
  onUpdate: (value: WorkflowView) => Promise<void>;
  onSettings: () => void;
}) {
  const [concept, setConcept] = useState("");
  const [genre, setGenre] = useState("");
  const [hook, setHook] = useState("");
  const [fineCount, setFineCount] = useState<number | null>(null);
  const [chapterOptions, setChapterOptions] = useState<ChapterOptions>({});
  const [provider, setProvider] = useState<"mock" | "compatible" | null>(null);
  const [feedback, setFeedback] = useState("");
  const [selectedArc, setSelectedArc] = useState("");
  const [edits, setEdits] = useState<Record<string, Partial<GuideEntry>>>({});
  const [manualCards, setManualCards] = useState<GuideEntry[]>([]);
  const [deferredCards, setDeferredCards] = useState<string[]>([]);
  const [cardMatches, setCardMatches] = useState<Record<string, string>>({});
  const [stateEdits, setStateEdits] = useState<Record<string, string>>({});
  const [acknowledgeCards, setAcknowledgeCards] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const state = view?.workflow;
  const run = view?.run;
  const running = workflowIsGenerating(view);
  const pending = run?.status === "awaiting_review" && run.entries;
  const cardReview = pending ? run.card_review : undefined;
  const volumeReview = state?.volume_card_review === true;
  const previewOutline = step === 3 && state?.outline_mode === "preview";
  const drafts = pending
    ? [
        ...pending,
        ...manualCards.filter(
          (card) => !pending.some((row) => row.key === card.key),
        ),
      ].map((entry) => ({ ...entry, ...edits[entry.key] }))
    : [];
  const awaitingInput = state?.awaiting_input === true;
  const hasMoreFineOutline =
    (state?.fine_remaining ?? 0) > 0 || state?.fine_next_arc === true;
  const canContinueFineOutline =
    step === 4 && !!state?.fine_checkpoint && state.batch_done > 0 && !pending;
  const boundary = state?.arc_boundary === true;
  const arcs = state?.available_arcs ?? [];
  const canAdoptArc =
    !!state &&
    arcs.length > 0 &&
    !running &&
    !pending &&
    (boundary || !state.rolling_outline || !state.arc_id || !state.arc_title);
  const canAdoptDuringReview =
    step === 5 && !!pending && !state?.rolling_outline && arcs.length > 0;
  const selectedArcId =
    arcs.find((arc) => arc.id === selectedArc)?.id ??
    arcs.find((arc) => arc.id === state?.suggested_arc_id)?.id ??
    arcs[0]?.id;
  const selectedProvider = provider || (configured ? "compatible" : "mock");
  const base = `/projects/${projectId}/workflow`;

  useEffect(() => {
    setFeedback(run?.feedback ?? state?.generation_options?.feedback ?? "");
    setFineCount(
      run?.fine_count ?? state?.generation_options?.fine_count ?? null,
    );
    setChapterOptions(
      run?.chapter_options ?? state?.generation_options?.chapter_options ?? {},
    );
    setEdits({});
    setManualCards([]);
    setDeferredCards([]);
    setCardMatches({});
    setStateEdits({});
    setAcknowledgeCards(false);
  }, [run?.id, state?.stage]);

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
    action:
      | "pause"
      | "generate"
      | "resume"
      | "retry"
      | "stop"
      | "skip"
      | "recover"
      | "use_arc"
      | "reference_arc"
      | "extend_arc"
      | "new_arc"
      | "new_volume"
      | "ending_arc"
      | "finish_story"
      | "return_to_arc"
      | "plan_fine"
      | "preview_volume"
      | "return_to_prose"
      | "reopen_arc",
  ) {
    void act("/control", {
      action,
      feedback,
      ...generationOptions,
      prepare_next: true,
      run_id: state?.run_id ?? null,
      arc_id:
        action === "reopen_arc"
          ? state?.reopen_arc?.id
          : action === "use_arc" || action === "reference_arc"
            ? selectedArcId
            : undefined,
    });
  }

  const reopenArcButton = state?.reopen_arc && (
    <button
      className="secondary"
      disabled={busy}
      onClick={() => control("reopen_arc")}
      title={state.reopen_arc.title}
    >
      {state.reopen_arc.id === state.arc_id
        ? "继续当前故事弧"
        : "返回上一故事弧"}
    </button>
  );

  function edit(key: string, change: Partial<GuideEntry>) {
    setEdits((all) => ({ ...all, [key]: { ...all[key], ...change } }));
  }

  function addCard(row: CardRequirement) {
    const kind = row.card_type === "character" ? "character" : "world";
    const firstField = Object.keys(moduleFields[kind] ?? {})[0];
    setManualCards((cards) => [
      ...cards,
      {
        key: row.key,
        kind,
        title: row.name,
        body: firstField ? "" : row.reason,
        parent_ref: null,
        chapter_count: null,
        card_name: row.name,
        card_type: row.card_type,
        modules: firstField ? { [firstField]: row.reason } : {},
      },
    ]);
  }

  function retryCards(recheck: boolean) {
    if (!run) return;
    void act("/cards", {
      run_id: run.id,
      entries: drafts,
      feedback,
      recheck,
      deferred_cards: deferredCards,
    });
  }

  function confirm(
    nextStep:
      | "manuscript"
      | "fine_outline"
      | "plan_ahead"
      | "adopt_arc" = "manuscript",
  ) {
    if (!pending) return;
    void act("/confirm", {
      run_id: run.id,
      entries: drafts,
      deferred_cards: deferredCards,
      card_matches: cardMatches,
      state_edits: Object.fromEntries(
        (cardReview?.state_changes ?? [])
          .filter((row) => stateEdits[row.key] !== undefined)
          .map((row) => [row.key, stateEdits[row.key]]),
      ),
      acknowledge_card_error: acknowledgeCards,
      next_step: nextStep,
      prepare_next: true,
      arc_id: nextStep === "adopt_arc" ? selectedArcId : undefined,
    });
  }

  const generationOptions = {
    fine_count: step === 4 ? fineCount : undefined,
    chapter_options: step === 5 ? chapterOptions : undefined,
  };
  const invalidOptions =
    (fineCount !== null &&
      (!Number.isInteger(fineCount) || fineCount < 1 || fineCount > 10)) ||
    (chapterOptions.target_words != null &&
      (!Number.isInteger(chapterOptions.target_words) ||
        chapterOptions.target_words < 1 ||
        chapterOptions.target_words > 20000));
  const suggestion = (
    <label>
      生成修改建议
      <textarea
        rows={3}
        value={feedback}
        maxLength={8000}
        onChange={(event) => setFeedback(event.target.value)}
        placeholder="可选。填写这次生成希望加强或调整的内容。"
      />
    </label>
  );
  const controls = (
    <div className="generation-fields">
      {step === 4 && (
        <label>
          本轮生成章数
          <input
            type="number"
            min={1}
            max={10}
            placeholder="10"
            value={fineCount ?? ""}
            onChange={(event) =>
              setFineCount(
                event.target.value ? Number(event.target.value) : null,
              )
            }
          />
        </label>
      )}
      {step === 5 && (
        <ChapterSettings
          value={chapterOptions}
          defaults={state?.chapter_defaults}
          onChange={setChapterOptions}
        />
      )}
      {suggestion}
    </div>
  );

  if (
    !visible ||
    (state && state.stage !== step && !(state.stage === 6 && canAdoptArc))
  )
    return null;
  if (!view) return <p className="muted auto-writing">正在读取创作进度…</p>;

  return (
    <section className="auto-writing" aria-label="AI 自动创作">
      {error && (
        <p className="danger-text" role="alert">
          {error}
        </p>
      )}
      {(canAdoptArc || canAdoptDuringReview) && (
        <section className="arc-picker" aria-label="使用已有大纲">
          <label>
            选择故事弧
            <select
              value={selectedArcId}
              onChange={(event) => setSelectedArc(event.target.value)}
            >
              {arcs.map((arc) => (
                <option key={arc.id} value={arc.id}>
                  {arc.title}
                  {arc.reference ? "（大纲参考）" : ""}
                </option>
              ))}
            </select>
          </label>
          <p className="muted">
            从选中的故事弧接着写。其余大纲保留在资料树，可在后续选用。
          </p>
          {canAdoptArc && (
            <div className="button-row">
              <button
                className="secondary"
                disabled={busy}
                onClick={() => control("use_arc")}
              >
                {state?.rolling_outline ? "采用这段大纲" : "切换到分段大纲"}
              </button>
              {!arcs.find((arc) => arc.id === selectedArcId)?.reference && (
                <button
                  className="text-btn"
                  disabled={busy}
                  onClick={() => control("reference_arc")}
                >
                  转为大纲参考
                </button>
              )}
            </div>
          )}
        </section>
      )}
      {boundary ? (
        <div className="arc-boundary">
          <h2>{state?.volume_title ? "这一卷写完了" : "这一段写完了"}</h2>
          {state?.arc_title && (
            <p className="muted">当前故事弧 · {state.arc_title}</p>
          )}
          {suggestion}
          <div className="button-row auto-actions">
            {reopenArcButton}
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                control(state?.ending_arc ? "finish_story" : "new_arc")
              }
            >
              {state?.ending_arc ? "确认全书完结" : "生成下一卷大纲"}
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => control("extend_arc")}
            >
              延续当前段
            </button>
            {state?.ending_arc && (
              <button
                className="secondary"
                disabled={busy}
                onClick={() => control("new_volume")}
              >
                生成下一卷大纲
              </button>
            )}
            <button
              className="secondary"
              disabled={busy}
              onClick={() => control("ending_arc")}
            >
              规划收尾
            </button>
            {!state?.ending_arc && (
              <button
                className="text-btn"
                disabled={busy}
                onClick={() => control("finish_story")}
              >
                全书完结
              </button>
            )}
          </div>
        </div>
      ) : !state ? (
        <form
          className="auto-start"
          onSubmit={(event) => {
            event.preventDefault();
            void act("/start", {
              concept,
              stage: step,
              provider: selectedProvider,
              genre,
              hook,
              feedback,
              ...generationOptions,
              confirm_before_generation: true,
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
          {step === 0 && (
            <div className="writing-fields">
              <label>
                题材
                <input
                  value={genre}
                  maxLength={1000}
                  onChange={(event) => setGenre(event.target.value)}
                />
              </label>
              <label>
                核心看点
                <textarea
                  rows={2}
                  value={hook}
                  maxLength={2000}
                  onChange={(event) => setHook(event.target.value)}
                />
              </label>
            </div>
          )}
          {controls}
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
            disabled={busy || invalidOptions || (step === 0 && !concept.trim())}
          >
            开始创作
          </button>
        </form>
      ) : (
        state.stage < 6 && (
          <>
            <div className="auto-heading">
              <div>
                <h2>
                  {volumeReview
                    ? "本卷设定与人物审核"
                    : previewOutline
                      ? "预拟下一卷大纲"
                      : (step === 5 && state.chapter_title) ||
                        GUIDE_STEPS[step].title}
                </h2>
                {step === 4 && state.fine_plan_title ? (
                  <p className="muted">细纲规划 · {state.fine_plan_title}</p>
                ) : (
                  state.rolling_outline &&
                  state.arc_title && (
                    <p className="muted">当前故事弧 · {state.arc_title}</p>
                  )
                )}
                {step === 5 && (
                  <p className="muted">
                    已确认 {state.chapters_done} / {state.chapters_total} 章
                  </p>
                )}
                {step === 4 && !awaitingInput && state.batch_total > 0 && (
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
              {!awaitingInput && (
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
              )}
            </div>
            {state.return_note && <p role="status">{state.return_note}</p>}
            {running && (
              <p role="status">
                {volumeReview
                  ? "正在核对本卷的关键人物、势力和设定……"
                  : previewOutline
                    ? "正在生成下一卷卷纲和故事弧……"
                    : "AI 正在生成本阶段草案……"}
              </p>
            )}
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
                  {previewOutline
                    ? state.preview_return
                      ? "保存为参考后，回到原来的细纲设置。"
                      : "保存为参考后，回到原来的创作进度。"
                    : step === 4 && !state.paused
                      ? hasMoreFineOutline
                        ? "确认本轮细纲后进入正文生成设置。写完已确认细纲对应的正文后，会回到下一轮细纲。"
                        : "确认本轮细纲后进入正文生成设置。"
                      : "确认后保存这份草案，并进入下一步。"}
                </p>
                {cardReview && (
                  <CardChecklist
                    review={cardReview}
                    deferred={deferredCards}
                    matches={cardMatches}
                    manualKeys={manualCards.map((entry) => entry.key)}
                    acknowledged={acknowledgeCards}
                    busy={busy}
                    onDefer={(key) => {
                      if (!deferredCards.includes(key))
                        setManualCards((cards) =>
                          cards.filter((entry) => entry.key !== key),
                        );
                      setDeferredCards((keys) =>
                        keys.includes(key)
                          ? keys.filter((item) => item !== key)
                          : [...keys, key],
                      );
                    }}
                    onMatch={(key, value) =>
                      setCardMatches((current) => ({
                        ...current,
                        [key]: value,
                      }))
                    }
                    onAdd={addCard}
                    onAck={setAcknowledgeCards}
                    onRetry={retryCards}
                  />
                )}
                {cardReview?.state_changes && (
                  <ArcStateReview
                    changes={cardReview.state_changes}
                    edits={stateEdits}
                    onEdit={(key, value) =>
                      setStateEdits((current) => ({ ...current, [key]: value }))
                    }
                  />
                )}
                {drafts.length > 0 && (
                  <DraftReview
                    key={run.id}
                    entries={drafts}
                    projectId={projectId}
                    runId={run.id}
                    provider={state.provider}
                    step={volumeReview ? 1 : step}
                    mode={state.outline_mode}
                    definitions={moduleFields}
                    savedEntries={savedEntries}
                    onEdit={edit}
                  />
                )}
              </>
            )}
            {!running && (
              <>
                {pending ? (
                  <details className="generation-fields">
                    <summary>调整后重新生成</summary>
                    {controls}
                    <button
                      className="secondary"
                      disabled={busy || invalidOptions}
                      onClick={() =>
                        cardReview ? retryCards(true) : control("retry")
                      }
                    >
                      {cardReview ? "按建议补查卡片" : "按设置重新生成"}
                    </button>
                  </details>
                ) : (
                  controls
                )}
                <div className="button-row auto-actions">
                  {reopenArcButton}
                  {awaitingInput && (
                    <button
                      className="primary"
                      disabled={busy || invalidOptions}
                      onClick={() => control("generate")}
                    >
                      {volumeReview
                        ? "开始核对制卡"
                        : previewOutline
                          ? "生成下一卷参考大纲"
                          : "开始生成"}
                    </button>
                  )}
                  {step === 5 && awaitingInput && state.can_plan_fine && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => control("plan_fine")}
                    >
                      继续生成细纲
                    </button>
                  )}
                  {step === 4 &&
                    awaitingInput &&
                    state.rolling_outline &&
                    state.arc_id && (
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => control("preview_volume")}
                      >
                        回卷纲
                      </button>
                    )}
                  {step === 5 &&
                    awaitingInput &&
                    state.rolling_outline &&
                    state.arc_id && (
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => control("preview_volume")}
                      >
                        预拟下一卷
                      </button>
                    )}
                  {step === 4 &&
                    awaitingInput &&
                    state.fine_plan_arc_id !== undefined && (
                      <button
                        className="text-btn"
                        disabled={busy}
                        onClick={() => control("return_to_prose")}
                      >
                        返回正文设置
                      </button>
                    )}
                  {run?.recovery_available && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() => control("recover")}
                    >
                      恢复已生成草案
                    </button>
                  )}
                  {canAdoptDuringReview && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => confirm("adopt_arc")}
                    >
                      确认本章并切换到分段大纲
                    </button>
                  )}
                  {!awaitingInput && !pending && (
                    <button
                      className="secondary"
                      disabled={busy || invalidOptions}
                      onClick={() => control("retry")}
                    >
                      {canContinueFineOutline && !feedback.trim()
                        ? "继续生成本轮细纲"
                        : "重试当前阶段"}
                    </button>
                  )}
                  {step === 4 && pending && hasMoreFineOutline && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => confirm("fine_outline")}
                    >
                      {state.paused ? "确认并留在细纲" : "确认并继续细纲"}
                    </button>
                  )}
                  {pending &&
                    state.rolling_outline &&
                    state.arc_id &&
                    (step === 4 || step === 5) && (
                      <button
                        className="secondary"
                        disabled={busy}
                        onClick={() => confirm("plan_ahead")}
                      >
                        确认并预拟下一卷
                      </button>
                    )}
                  {previewOutline && (
                    <button
                      className="text-btn"
                      disabled={busy}
                      onClick={() => control("return_to_arc")}
                    >
                      {state.preview_return ? "返回细纲设置" : "返回当前段"}
                    </button>
                  )}
                  {pending && (
                    <button
                      className="primary"
                      disabled={busy}
                      onClick={() => confirm()}
                    >
                      {volumeReview
                        ? "确认制卡并进入细纲"
                        : previewOutline
                          ? "保存为大纲参考"
                          : state.paused
                            ? "确认并保存"
                            : step === 4
                              ? "确认并进入正文"
                              : "确认并继续"}
                    </button>
                  )}
                  {step < 5 &&
                    !(step === 3 && state.rolling_outline) &&
                    (step !== 4 ||
                      (state.can_write_current &&
                        state.fine_plan_arc_id === undefined)) && (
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
        )
      )}
    </section>
  );
}
