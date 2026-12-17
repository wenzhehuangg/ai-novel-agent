export type ModuleValues = Record<string, string | number>;
export type ModuleDefinitions = Record<string, Record<string, string>>;

export type ChapterOptions = {
  target_words?: number | null;
  viewpoint?: string;
  style?: string;
  scenes?: string;
  required_events?: string;
};

export function renderModules(
  fields: Record<string, string>,
  values: ModuleValues,
) {
  return Object.entries(fields)
    .filter(([key]) => String(values[key] ?? "").trim())
    .map(([key, label]) => `## ${label}\n\n${values[key]}`)
    .join("\n\n");
}

export function WritingFields({
  fields,
  values,
  onChange,
}: {
  fields: Record<string, string>;
  values: ModuleValues;
  onChange: (key: string, value: string | number) => void;
}) {
  return (
    <div className="writing-fields">
      {Object.entries(fields).map(([key, label]) => (
        <label key={key}>
          {label}
          {key === "target_words" ? (
            <input
              type="number"
              min={1}
              max={20000}
              value={values[key] ?? ""}
              onChange={(event) =>
                onChange(
                  key,
                  event.target.value ? Number(event.target.value) : "",
                )
              }
            />
          ) : (
            <textarea
              rows={2}
              maxLength={12000}
              value={values[key] ?? ""}
              onChange={(event) => onChange(key, event.target.value)}
            />
          )}
        </label>
      ))}
    </div>
  );
}

export function ChapterSettings({
  value,
  defaults,
  onChange,
}: {
  value: ChapterOptions;
  defaults?: ChapterOptions;
  onChange: (value: ChapterOptions) => void;
}) {
  const labels = {
    viewpoint: "本章叙事视角",
    style: "本章文风",
    scenes: "本章重点场景",
    required_events: "本章必须保留的情节",
  } as const;
  return (
    <div className="writing-fields">
      <label>
        本章目标字数
        <input
          type="number"
          min={1}
          max={20000}
          value={value.target_words ?? ""}
          placeholder={
            defaults?.target_words
              ? String(defaults.target_words)
              : "沿用全书默认"
          }
          onChange={(event) =>
            onChange({
              ...value,
              target_words: event.target.value
                ? Number(event.target.value)
                : null,
            })
          }
        />
      </label>
      {Object.entries(labels).map(([name, label]) => {
        const key = name as keyof typeof labels;
        const field = key === "viewpoint" || key === "style";
        return (
          <label key={key}>
            {label}
            <textarea
              rows={field ? 1 : 2}
              maxLength={2000}
              value={value[key] ?? ""}
              placeholder={
                field ? defaults?.[key] || "沿用全书默认" : undefined
              }
              onChange={(event) =>
                onChange({ ...value, [key]: event.target.value })
              }
            />
          </label>
        );
      })}
    </div>
  );
}
