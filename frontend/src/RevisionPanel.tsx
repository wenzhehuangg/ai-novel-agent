import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { components } from "./generated/api";
import { MarkdownContent } from "./MarkdownContent";
import type { CollaborationStart } from "./CollaborationDialog";

type RevisionRequest = components["schemas"]["RevisionRequest"];
type RevisionResult = components["schemas"]["RevisionResult"];
type Turn = components["schemas"]["DiscussionTurn"];
export type RevisionContent = components["schemas"]["RevisionContent"];

type RevisionPanelProps = {
  projectId: string;
  target: RevisionRequest["target"];
  content: RevisionContent;
  fields?: Record<string, string>;
  provider: "mock" | "compatible";
  model?: string;
  mode: "discuss" | "rewrite";
  applyLabel: string;
  onApply: (candidate: RevisionContent) => void;
  onClose: () => void;
  onCollaborate?: (start: CollaborationStart) => void;
};

export function RevisionPanel({
  projectId,
  target,
  content,
  fields,
  provider,
  model,
  mode,
  applyLabel,
  onApply,
  onClose,
  onCollaborate,
}: RevisionPanelProps) {
  const [instruction, setInstruction] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [candidate, setCandidate] = useState<RevisionContent | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const discussing = mode === "discuss";

  async function submit(action: "discuss" | "rewrite") {
    const text = instruction.trim();
    if (busy || (!text && (action === "discuss" || !turns.length))) return;
    setBusy(true);
    setError("");
    try {
      const result = await api<RevisionResult>(
        `/projects/${projectId}/revision-assistance`,
        "POST",
        {
          target,
          content,
          provider,
          model: model ?? "",
          action,
          instruction: text,
          discussion: turns.slice(-24),
        } satisfies RevisionRequest,
      );
      if (result.reply) {
        setTurns([
          ...turns,
          { role: "user", content: text },
          { role: "assistant", content: result.reply },
        ]);
        setInstruction("");
        setCandidate(null);
      }
      if (result.candidate) setCandidate(result.candidate);
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "条目协作请求失败，请重试。",
      );
    } finally {
      setBusy(false);
    }
  }

  const changes = candidate
    ? [
        ...Object.entries(candidate.modules ?? {})
          .filter(([key, value]) => value !== content.modules?.[key])
          .map(([key, value]) => ({ label: fields?.[key] ?? key, value })),
        ...(candidate.body !== content.body
          ? [{ label: "文本", value: candidate.body }]
          : []),
        ...(candidate.chapter_count != null &&
        candidate.chapter_count !== content.chapter_count
          ? [{ label: "计划章数", value: candidate.chapter_count }]
          : []),
      ]
    : [];

  return (
    <section
      className="revision-panel"
      aria-label={discussing ? "条目讨论" : "单条重写"}
    >
      <div className="revision-heading">
        <strong>
          {discussing ? "讨论修改方案" : "只重写这一条"} · {content.title}
        </strong>
        <button type="button" className="text-btn" onClick={onClose}>
          关闭
        </button>
      </div>
      {discussing && (
        <>
          <p className="muted">
            可以追问这段写法的用意、剧情依据和取舍。敲定方向后，再生成修改提案。
          </p>
          {turns.length > 0 && (
            <ol className="revision-turns" role="log" aria-label="讨论记录">
              {turns.map((turn, index) => (
                <li key={index} data-role={turn.role}>
                  <strong>{turn.role === "user" ? "你" : "创作助手"}</strong>
                  {turn.role === "assistant" ? (
                    <MarkdownContent text={turn.content} />
                  ) : (
                    <p>{turn.content}</p>
                  )}
                </li>
              ))}
            </ol>
          )}
        </>
      )}
      <label>
        {discussing ? "讨论或补充要求" : "这条要怎么改"}
        <textarea
          rows={3}
          maxLength={4000}
          value={instruction}
          disabled={busy}
          onChange={(event) => {
            setInstruction(event.target.value);
            setCandidate(null);
          }}
          placeholder={
            discussing
              ? "例如，为什么让这个人物在这里转变立场？"
              : "例如，加强人物动机，保留已有关键关系。"
          }
        />
      </label>
      <div className="button-row">
        {discussing && (
          <button
            type="button"
            className="secondary"
            disabled={busy || !instruction.trim()}
            onClick={() => void submit("discuss")}
          >
            发送
          </button>
        )}
        <button
          type="button"
          className="primary"
          disabled={busy || (!instruction.trim() && !turns.length)}
          onClick={() => void submit("rewrite")}
        >
          {discussing ? "按讨论生成修改提案" : "生成单条修改提案"}
        </button>
        {discussing && onCollaborate && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              onCollaborate({
                turns,
                instruction,
                focusId:
                  target.kind === "saved" ? target.entity_id : target.entry_key,
              })
            }
          >
            扩展为联动修改
          </button>
        )}
      </div>
      {busy && (
        <p role="status" className="muted">
          正在等待模型回复…
        </p>
      )}
      {error && (
        <p role="alert" className="danger-text">
          {error}
        </p>
      )}
      {candidate && (
        <section className="revision-result" aria-label="单条修改提案">
          <h3>修改提案</h3>
          {changes.length ? (
            <>
              <dl>
                {changes.map(({ label, value }) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>
                      {value === "" ? (
                        "清空"
                      ) : (
                        <MarkdownContent text={String(value)} />
                      )}
                    </dd>
                  </div>
                ))}
              </dl>
              <button
                type="button"
                className="secondary"
                onClick={() => onApply(candidate)}
              >
                {applyLabel}
              </button>
            </>
          ) : (
            <p className="muted">
              模型给出的内容和当前条目相同。可以补充要求再生成。
            </p>
          )}
        </section>
      )}
    </section>
  );
}

export function RevisionDialog(props: RevisionPanelProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="draft-dialog revision-dialog"
      aria-label="讨论条目修改"
      onCancel={(event) => {
        event.preventDefault();
        props.onClose();
      }}
    >
      <div className="draft-dialog-body">
        <RevisionPanel {...props} />
      </div>
    </dialog>
  );
}
