import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { api, type Entity } from "./api";
import type { components } from "./generated/api";
import type { CollaborationStart } from "./CollaborationDialog";
import { MarkdownContent } from "./MarkdownContent";

type Finding = components["schemas"]["Finding"];
export type ConsistencyView = components["schemas"]["ConsistencyView"];
const labels: Record<Finding["kind"], string> = {
  state: "剧情状态",
  impact: "条目联动",
  character_knowledge: "人物知情时点",
  spoiler: "提前揭晓",
  reader_gap: "读者理解前提",
};

export function ConsistencyDialog({
  projectId,
  items,
  activeId,
  view,
  onUpdate,
  onDiscuss,
  onVisit,
  onClose,
}: {
  projectId: string;
  items: Entity[];
  activeId?: string;
  view: ConsistencyView | null;
  onUpdate: (result: ConsistencyView) => void;
  onDiscuss: (start: CollaborationStart) => void;
  onVisit: (id: string) => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [scope, setScope] = useState(activeId ?? "");
  const [mode, setMode] = useState<Finding["status"]>("open");
  const [error, setError] = useState("");
  const entries = new Map(
    items.filter((row) => !row.deleted).map((row) => [row.id, row]),
  );
  const volumes = Array.from(entries.values()).filter(
    (row) => row.kind === "volume",
  );
  const endpoint = "/projects/" + projectId + "/consistency";
  const shown = view?.findings.filter((row) => row.status === mode) ?? [];
  const title = (id: string) => entries.get(id)?.title ?? "原条目已移除";

  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal();
  }, []);

  async function send(path: string, method: string, data: unknown) {
    setBusy(true);
    setError("");
    try {
      onUpdate(await api<ConsistencyView>(endpoint + path, method, data));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "检查请求暂时不可用。");
    } finally {
      setBusy(false);
    }
  }

  function discuss(finding: Finding) {
    const evidence = finding.evidence
      .map((ref) => "「" + title(ref.entry_id) + "」\n" + ref.quote)
      .join("\n\n");
    onDiscuss({
      focusId: finding.anchor_id,
      instruction:
        "帮我判断这条一致性提示，并讨论有哪些联动改法。\n\n" +
        finding.summary +
        "\n\n" +
        evidence,
    });
  }

  return (
    <dialog
      ref={dialog}
      className="draft-dialog collab-dialog"
      aria-label="一致性检查"
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <header>
        <h2>一致性检查</h2>
        <button
          className="icon-btn"
          aria-label="关闭一致性检查"
          onClick={onClose}
        >
          <X size={18} />
        </button>
      </header>
      <div className="draft-dialog-body collab-body">
        <div className="collab-check-controls">
          <label>
            检查范围
            <select
              value={scope}
              onChange={(event) => setScope(event.target.value)}
            >
              <option value="">全书</option>
              {activeId && !volumes.some((row) => row.id === activeId) && (
                <option value={activeId}>当前条目所在卷或关联资料</option>
              )}
              {volumes.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.title}
                </option>
              ))}
            </select>
          </label>
          <button
            className="secondary"
            disabled={busy}
            onClick={() =>
              void send("/check", "POST", { entry_id: scope || null })
            }
          >
            检查所选范围
          </button>
        </div>
        <label className="small-check">
          <input
            type="checkbox"
            checked={view?.auto_ai ?? true}
            disabled={busy || !view}
            onChange={(event) =>
              void send("/settings", "PUT", { auto_ai: event.target.checked })
            }
          />
          保存后用已配置的 API 检查相关内容
        </label>
        {!view && <p role="status">正在读取检查记录…</p>}
        {view && (
          <p className="muted" role="status">
            {view.pending || view.checking
              ? "后台正在检查 · 待查 " + view.pending + " 个条目"
              : view.last_checked
                ? "上次检查 " + new Date(view.last_checked).toLocaleString()
                : "正在等待首次检查"}
            {!view.configured && " · 当前使用本地规则"}
          </p>
        )}
        {(error || view?.last_error) && (
          <p role="alert" className="danger-text">
            {error || view?.last_error}
          </p>
        )}
        <div className="button-row">
          <button
            className={mode === "open" ? "primary" : "secondary"}
            onClick={() => setMode("open")}
          >
            待复核
          </button>
          <button
            className={mode === "ignored" ? "primary" : "secondary"}
            onClick={() => setMode("ignored")}
          >
            已标记有意如此
          </button>
        </div>
        {view && !shown.length && <p className="muted">当前没有这类提示。</p>}
        <ul className="collab-findings">
          {shown.map((finding) => (
            <li key={finding.id}>
              <strong>
                {labels[finding.kind]} · {title(finding.anchor_id)}
              </strong>
              <p className="muted">
                {finding.method === "ai" ? "AI 审校 · 需作者判断" : "本地检查"}
              </p>
              <MarkdownContent text={finding.summary} />
              <details>
                <summary>查看依据</summary>
                {finding.evidence.map((row, i) => (
                  <blockquote key={i}>
                    <button
                      className="text-btn"
                      disabled={!entries.has(row.entry_id)}
                      onClick={() => onVisit(row.entry_id)}
                    >
                      {title(row.entry_id)}
                    </button>
                    <MarkdownContent text={row.quote} />
                  </blockquote>
                ))}
              </details>
              <div className="button-row">
                <button className="secondary" onClick={() => discuss(finding)}>
                  讨论修复
                </button>
                <button
                  className="text-btn"
                  disabled={busy}
                  onClick={() =>
                    void send("/findings/" + finding.id, "PUT", {
                      status: finding.status === "open" ? "ignored" : "open",
                    })
                  }
                >
                  {finding.status === "open"
                    ? "标记为有意如此"
                    : "重新列为待复核"}
                </button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </dialog>
  );
}
