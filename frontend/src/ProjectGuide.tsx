import type { Entity, Kind } from "./api";

export const GUIDE_STEPS: {
  title: string;
  description: string;
  group: string;
  entries: { kind: Kind; label: string }[];
}[] = [
  {
    title: "想法灵感",
    description: "写下让你想创作这本书的灵感、核心矛盾，或一个想追问的问题。",
    group: "idea",
    entries: [{ kind: "idea", label: "创意" }],
  },
  {
    title: "世界观和人物",
    description: "先确定故事发生在哪里、主角想要什么，以及谁或什么在阻碍他。",
    group: "world",
    entries: [
      { kind: "world", label: "世界设定" },
      { kind: "character", label: "人物" },
    ],
  },
  {
    title: "初步大纲约束",
    description:
      "记录大纲必须遵循的规则，例如故事终点、时间跨度、视角和不可改动的设定。",
    group: "world",
    entries: [{ kind: "world", label: "大纲约束" }],
  },
  {
    title: "大纲",
    description: "规划一卷的主线、转折和全部故事弧，写完这一卷再决定下一卷。",
    group: "outline",
    entries: [
      { kind: "book", label: "总纲" },
      { kind: "volume", label: "卷纲" },
      { kind: "arc", label: "故事弧" },
    ],
  },
  {
    title: "细纲",
    description:
      "按章节或场景写清目标、冲突及结果。用于生成正文的章节大纲可手动标为正式。",
    group: "outline",
    entries: [
      { kind: "chapter", label: "章节" },
      { kind: "scene", label: "场景" },
    ],
  },
  {
    title: "正文",
    description:
      "选择要写作的章节，创建正文。你可以直接写，也可以让助手根据正式大纲生成候选。",
    group: "manuscript",
    entries: [{ kind: "manuscript", label: "正文" }],
  },
];

export const CONSTRAINT_STEP = 2;

export function belongsToStep(entity: Entity, step: number) {
  return (
    !entity.deleted &&
    GUIDE_STEPS[step]?.entries.some(({ kind }) => kind === entity.kind) &&
    (entity.kind !== "world" ||
      (entity.attributes?.guide_role === "outline_constraints") ===
        (step === CONSTRAINT_STEP))
  );
}

export function ProjectGuide({
  step,
  items,
  editing,
  dirty,
  busy,
  automated,
  previewOutline,
  onStep,
  onNext,
  onCreate,
  onSelect,
  onClose,
  onAutomate,
}: {
  step: number;
  items: Entity[];
  editing: boolean;
  dirty: boolean;
  busy: boolean;
  automated: boolean;
  previewOutline: boolean;
  onStep: (step: number) => void;
  onNext: () => void;
  onCreate: (kind: Kind, label: string) => void;
  onSelect: (entity: Entity) => void;
  onClose: () => void;
  onAutomate: () => void;
}) {
  const stage = GUIDE_STEPS[step];
  const entries = items.filter((entity) => belongsToStep(entity, step));
  return (
    <section className="project-guide" aria-label="小说创作引导">
      <div className="guide-steps" aria-label="创作阶段">
        {GUIDE_STEPS.map(({ title }, index) => (
          <button
            key={title}
            type="button"
            aria-current={step === index ? "step" : undefined}
            disabled={busy}
            onClick={() => onStep(index)}
          >
            {title}
          </button>
        ))}
      </div>
      <div className="guide-heading">
        <div>
          <h2>{stage.title}</h2>
          <p>
            {previewOutline
              ? "提前规划下一卷的主线、转折和故事弧，留作日后采用的参考。"
              : stage.description}
          </p>
        </div>
        <button className="text-btn" onClick={onClose}>
          收起引导
        </button>
      </div>
      {!editing && entries.length > 0 && (
        <div className="button-row">
          {entries.map((entry) => (
            <button key={entry.id} onClick={() => onSelect(entry)}>
              {entry.title}
            </button>
          ))}
        </div>
      )}
      {!automated && (
        <div className="guide-actions">
          <div className="button-row">
            {stage.entries.map(({ kind, label }) => (
              <button
                key={kind}
                className="secondary"
                disabled={busy}
                onClick={() => onCreate(kind, label)}
              >
                新建{label}
              </button>
            ))}
          </div>
          <div className="button-row">
            {step > 0 && (
              <button
                className="text-btn"
                disabled={busy}
                onClick={() => onStep(step - 1)}
              >
                上一步
              </button>
            )}
            {editing && (
              <button
                className="secondary"
                disabled={busy}
                onClick={onAutomate}
              >
                用 AI 从这一步开始
              </button>
            )}
            <button
              className={editing ? "primary compact" : "secondary compact"}
              disabled={busy}
              onClick={onNext}
            >
              {editing && dirty
                ? step === GUIDE_STEPS.length - 1
                  ? "保存并完成引导"
                  : "保存并继续"
                : step === GUIDE_STEPS.length - 1
                  ? "完成引导"
                  : entries.length
                    ? "下一步"
                    : "跳过此步"}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
