import { useState } from "react";
import type { Entity } from "./api";

const fields: Record<string, [string, string][]> = {
  idea: [
    ["premise", "一句话创意"],
    ["audience", "目标读者"],
    ["theme", "核心主题"],
  ],
  world: [
    ["aliases", "别名（用逗号分隔）"],
    ["limits", "限制与代价"],
    ["scope", "适用范围"],
  ],
  character: [
    ["identity", "身份与背景"],
    ["motivation", "动机与目标"],
    ["personality", "性格与缺陷"],
    ["voice", "语言与行为特点"],
    ["known_information", "人物已知信息"],
    ["author_secrets", "仅作者掌握的秘密"],
  ],
  style: [
    ["viewpoint", "叙事视角"],
    ["rhythm", "语言与节奏"],
    ["avoid", "避免的表达"],
    ["sample_category", "范文场景类型"],
  ],
  outline: [
    ["goal", "目标"],
    ["conflict", "冲突"],
    ["events", "主要事件"],
    ["outcome", "结果"],
    ["foreshadowing", "伏笔与铺垫"],
  ],
};
type Relationship = { target_id: string; type: string; notes?: string };
export function AssetProperties({
  entity,
  items,
  onChange,
}: {
  entity: Entity;
  items: Entity[];
  onChange: (attributes: Record<string, unknown>) => void;
}) {
  const [target, setTarget] = useState(""),
    [relationType, setRelationType] = useState("关联"),
    [notes, setNotes] = useState("");
  const attrs = entity.attributes || {};
  const fieldList =
    fields[entity.kind] ||
    (["book", "volume", "arc", "chapter", "scene"].includes(entity.kind)
      ? fields.outline
      : []);
  const relationships = Array.isArray(attrs.relationships)
    ? (attrs.relationships as Relationship[])
    : [];
  return (
    <>
      <h3>创作属性</h3>
      <p className="muted">
        所有字段都可以留空，也可以直接在正文中自由组织资料。
      </p>
      {fieldList.map(([key, label]) => (
        <label key={key}>
          {label}
          <textarea
            aria-label={label}
            rows={key === "author_secrets" ? 3 : 2}
            value={typeof attrs[key] === "string" ? (attrs[key] as string) : ""}
            onChange={(e) => onChange({ ...attrs, [key]: e.target.value })}
          />
        </label>
      ))}
      {["world", "style"].includes(entity.kind) && (
        <label className="core-check">
          <input
            type="checkbox"
            checked={attrs.core !== false}
            onChange={(e) => onChange({ ...attrs, core: e.target.checked })}
          />
          将此条目作为核心约束，相关任务必须读取
        </label>
      )}
      <h3>关联条目</h3>
      {relationships.map((r, i) => {
        const other = items.find((x) => x.id === r.target_id);
        return (
          <div key={i} className="relationship-row">
            <div>
              <strong>
                {other?.title || "未知条目"}
                {other?.deleted ? "（已在回收站）" : ""}
              </strong>
              <span>
                {r.type}
                {r.notes ? " · " + r.notes : ""}
              </span>
            </div>
            <button
              aria-label={"移除关联 " + other?.title}
              onClick={() =>
                onChange({
                  ...attrs,
                  relationships: relationships.filter((_, j) => i !== j),
                })
              }
            >
              移除
            </button>
          </div>
        );
      })}
      <div className="relationship-add">
        <label>
          目标条目
          <select
            aria-label="关联目标"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
          >
            <option value="">选择当前项目中的条目</option>
            {items
              .filter((x) => !x.deleted && x.id !== entity.id)
              .map((x) => (
                <option key={x.id} value={x.id}>
                  {x.title}
                </option>
              ))}
          </select>
        </label>
        <div className="form-row">
          <label>
            关系类型
            <input
              aria-label="关系类型"
              value={relationType}
              onChange={(e) => setRelationType(e.target.value)}
            />
          </label>
          <label>
            说明
            <input
              aria-label="关系说明"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </label>
        </div>
        <button
          className="secondary"
          disabled={!target || !relationType.trim()}
          onClick={() => {
            onChange({
              ...attrs,
              relationships: [
                ...relationships,
                { target_id: target, type: relationType.trim(), notes },
              ],
            });
            setTarget("");
            setNotes("");
          }}
        >
          添加关联
        </button>
      </div>
    </>
  );
}
