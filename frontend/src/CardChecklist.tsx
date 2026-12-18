import { MarkdownContent } from "./MarkdownContent";

export type CardRequirement = {
  key: string;
  name: string;
  card_type: "character" | "faction" | "setting";
  reason: string;
  required: boolean;
  status: "existing" | "draft" | "ambiguous" | "missing";
  matches: { title: string; id?: string; key?: string }[];
};

export type CardReview = {
  error: string | null;
  scanned: boolean;
  requirements: CardRequirement[];
  state_changes?: {
    key: string;
    arc_id: string;
    arc_title: string;
    card_title: string;
    change: string;
  }[];
};

const labels = { character: "人物", faction: "势力", setting: "设定" };
const states = {
  existing: "已有卡片",
  draft: "待审卡片",
  ambiguous: "待选关联",
  missing: "缺少卡片",
};

export function ArcStateReview({
  changes,
  edits,
  onEdit,
}: {
  changes: NonNullable<CardReview["state_changes"]>;
  edits: Record<string, string>;
  onEdit: (key: string, value: string) => void;
}) {
  const byArc = new Map<string, typeof changes>();
  for (const row of changes) {
    const group = byArc.get(row.arc_id) ?? [];
    group.push(row);
    byArc.set(row.arc_id, group);
  }
  return (
    <section className="card-checklist" aria-label="故事弧状态变更">
      <h3>故事弧状态变更</h3>
      {changes.length === 0 ? (
        <p className="muted">本卷暂无建议更新的长期状态。</p>
      ) : (
        <>
          <p className="muted">在这里审核弧末的预期变化。清空某项即可略过。</p>
          {[...byArc.values()].map((group) => (
            <fieldset className="arc-state-group" key={group[0].arc_id}>
              <legend>{group[0].arc_title}</legend>
              {group.map((row) => (
                <div key={row.key}>
                  <strong>{row.card_title}</strong>
                  <MarkdownContent text={edits[row.key] ?? row.change} />
                  <details className="draft-source">
                    <summary>编辑{row.card_title}状态</summary>
                    <label>
                      {row.card_title}
                      <textarea
                        rows={2}
                        maxLength={440}
                        value={edits[row.key] ?? row.change}
                        onChange={(event) =>
                          onEdit(row.key, event.target.value)
                        }
                      />
                    </label>
                  </details>
                </div>
              ))}
            </fieldset>
          ))}
        </>
      )}
    </section>
  );
}

export function CardChecklist({
  review,
  deferred,
  matches,
  manualKeys,
  acknowledged,
  busy,
  onDefer,
  onMatch,
  onAdd,
  onAck,
  onRetry,
}: {
  review: CardReview;
  deferred: string[];
  matches: Record<string, string>;
  manualKeys: string[];
  acknowledged: boolean;
  busy: boolean;
  onDefer: (key: string) => void;
  onMatch: (key: string, value: string) => void;
  onAdd: (row: CardRequirement) => void;
  onAck: (value: boolean) => void;
  onRetry: (recheck: boolean) => void;
}) {
  return (
    <section className="card-checklist" aria-label="制卡核对清单">
      <h3>制卡核对清单</h3>
      {review.error && (
        <p role="alert" className="danger-text">
          {review.error}
        </p>
      )}
      {!review.error && !review.requirements.length && (
        <p className="muted">本轮无需新增关键卡片。</p>
      )}
      {review.requirements.length > 0 && (
        <ul>
          {review.requirements.map((row) => {
            const later = deferred.includes(row.key);
            const manual = manualKeys.includes(row.key);
            return (
              <li key={row.key}>
                <div>
                  <strong>
                    {labels[row.card_type]} · {row.name}
                  </strong>
                  <span className="muted">
                    {later
                      ? "后续补充"
                      : manual
                        ? "已加入手动卡片"
                        : states[row.status]}
                  </span>
                  <MarkdownContent text={row.reason} />
                  {row.status === "ambiguous" && !later && (
                    <label>
                      为{row.name}选择卡片
                      <select
                        value={matches[row.key] ?? ""}
                        onChange={(event) =>
                          onMatch(row.key, event.target.value)
                        }
                      >
                        <option value="">请选择</option>
                        {row.matches.map((item) => (
                          <option
                            key={item.id ?? item.key}
                            value={item.id ?? item.key}
                          >
                            {item.title}
                          </option>
                        ))}
                      </select>
                      {matches[row.key] && (
                        <span className="muted">
                          本次只确认选中的关联卡片。
                        </span>
                      )}
                    </label>
                  )}
                </div>
                <div className="button-row">
                  {row.status === "missing" && !manual && !later && (
                    <button
                      className="secondary"
                      disabled={busy}
                      onClick={() => onAdd(row)}
                    >
                      手动补卡
                    </button>
                  )}
                  {(row.status === "missing" || row.status === "ambiguous") && (
                    <button
                      className="text-btn"
                      disabled={busy}
                      onClick={() => onDefer(row.key)}
                    >
                      {later ? "取消后续补充" : "后续补充"}
                    </button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {!review.scanned && (
        <label className="card-manual-ack">
          <input
            type="checkbox"
            checked={acknowledged}
            onChange={(event) => onAck(event.target.checked)}
          />{" "}
          我已人工核对关键卡片
        </label>
      )}
      <div className="button-row">
        {review.requirements.some(
          (row) =>
            row.required &&
            row.status === "missing" &&
            !manualKeys.includes(row.key) &&
            !deferred.includes(row.key),
        ) && (
          <button
            className="secondary"
            disabled={busy}
            onClick={() => onRetry(false)}
          >
            补生成缺项
          </button>
        )}
        <button
          className="text-btn"
          disabled={busy}
          onClick={() => onRetry(true)}
        >
          重新核对制卡
        </button>
      </div>
    </section>
  );
}
