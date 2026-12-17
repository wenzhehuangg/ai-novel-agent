import { useState } from "react";
import type { Entity } from "./api";

type StoryState = {
  arc_id: string;
  arc_title: string;
  change: string;
  status: string;
};

export function StoryStateEditor({
  entity,
  items,
  onChange,
}: {
  entity: Entity;
  items: Entity[];
  onChange: (attributes: Record<string, unknown>) => void;
}) {
  const [stateArc, setStateArc] = useState("");
  const [stateChange, setStateChange] = useState("");
  const attrs = entity.attributes || {};
  const stateRows = Array.isArray(attrs.story_states)
    ? (attrs.story_states as StoryState[]).filter(
        (row) =>
          row &&
          typeof row.arc_id === "string" &&
          typeof row.change === "string",
      )
    : [];
  const showStoryStates =
    entity.kind === "character" ||
    (entity.kind === "world" && attrs.guide_role !== "outline_constraints");
  const availableArcs = showStoryStates
    ? items.filter(
        (item) =>
          item.kind === "arc" &&
          !item.deleted &&
          item.status === "Canon" &&
          !stateRows.some((row) => row.arc_id === item.id),
      )
    : [];
  const selectedArc = availableArcs.find((item) => item.id === stateArc);

  if (!showStoryStates && stateRows.length === 0) return null;
  return (
    <section
      className="card-checklist story-state-editor"
      aria-label="按故事弧记录的剧情状态"
    >
      <h3>剧情状态</h3>
      {stateRows.length === 0 && (
        <p className="muted">这张卡还没有剧情状态记录。</p>
      )}
      {stateRows.map((row, index) => {
        const arc = items.find(
          (item) =>
            item.id === row.arc_id && !item.deleted && item.status === "Canon",
        );
        const title = arc?.title || row.arc_title;
        return (
          <fieldset className="arc-state-group" key={`${row.arc_id}:${index}`}>
            <legend>
              {title}
              {!arc && "（大纲当前不可用）"}
            </legend>
            <label>
              状态
              <select
                value={row.status}
                onChange={(event) =>
                  onChange({
                    ...attrs,
                    story_states: stateRows.map((state, i) =>
                      i === index
                        ? { ...state, status: event.target.value }
                        : state,
                    ),
                  })
                }
              >
                <option value="planned">计划中</option>
                <option value="active">已生效</option>
                <option value="review">待复核</option>
              </select>
            </label>
            <label>
              状态变化
              <textarea
                rows={2}
                maxLength={440}
                value={row.change}
                onChange={(event) =>
                  onChange({
                    ...attrs,
                    story_states: stateRows.map((state, i) =>
                      i === index
                        ? { ...state, change: event.target.value }
                        : state,
                    ),
                  })
                }
              />
            </label>
          </fieldset>
        );
      })}
      {availableArcs.length > 0 && (
        <details className="add-story-state">
          <summary>添加状态记录</summary>
          <div className="arc-state-group">
            <label>
              所属故事弧
              <select
                value={stateArc}
                onChange={(event) => setStateArc(event.target.value)}
              >
                <option value="">请选择</option>
                {availableArcs.map((arc) => (
                  <option key={arc.id} value={arc.id}>
                    {arc.title}
                  </option>
                ))}
              </select>
            </label>
            <label>
              弧末状态变化
              <textarea
                rows={2}
                maxLength={440}
                value={stateChange}
                onChange={(event) => setStateChange(event.target.value)}
              />
            </label>
            <button
              type="button"
              className="secondary"
              disabled={!selectedArc || !stateChange.trim()}
              onClick={() => {
                if (!selectedArc) return;
                onChange({
                  ...attrs,
                  story_states: [
                    ...stateRows,
                    {
                      arc_id: selectedArc.id,
                      arc_title: selectedArc.title,
                      change: stateChange.trim(),
                      status: "planned",
                    },
                  ],
                });
                setStateArc("");
                setStateChange("");
              }}
            >
              添加到卡片
            </button>
          </div>
        </details>
      )}
      {showStoryStates &&
        stateRows.length === 0 &&
        availableArcs.length === 0 && (
          <p className="muted">确认故事弧后即可按弧添加状态。</p>
        )}
    </section>
  );
}
