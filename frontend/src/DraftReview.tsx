import { useEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import type { Entity, Kind } from "./api";
import { RevisionPanel } from "./RevisionPanel";
import { MarkdownContent } from "./MarkdownContent";
import {
  CollaborationDialog,
  type CollaborationStart,
} from "./CollaborationDialog";
import {
  renderModules,
  WritingFields,
  type ModuleDefinitions,
  type ModuleValues,
} from "./WritingFields";

export type GuideEntry = {
  key: string;
  kind: Kind;
  title: string;
  body: string;
  parent_ref: string | null;
  chapter_count: number | null;
  modules?: ModuleValues;
  card_type?: "character" | "faction" | "setting" | null;
  card_name?: string | null;
};

function entryLabel(entry: GuideEntry) {
  return entry.card_type === "faction" ? "势力" : labels[entry.kind];
}

const labels: Partial<Record<Kind, string>> = {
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

export function DraftReview({
  entries,
  projectId,
  runId,
  provider,
  step,
  mode,
  definitions,
  savedEntries,
  onEdit,
}: {
  entries: GuideEntry[];
  projectId: string;
  runId: string;
  provider: "mock" | "compatible";
  step: number;
  mode?: string | null;
  definitions: ModuleDefinitions;
  savedEntries: Entity[];
  onEdit: (key: string, change: Partial<GuideEntry>) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [activeKey, setActiveKey] = useState<string | null>(null);
  const [collaboration, setCollaboration] = useState<CollaborationStart | null>(
    null,
  );
  const [assistance, setAssistance] = useState<{
    key: string;
    mode: "discuss" | "rewrite";
  } | null>(null);
  const active = entries.find((entry) => entry.key === activeKey);
  const index = active ? entries.indexOf(active) : -1;

  useEffect(() => {
    if (activeKey && dialog.current && !dialog.current.open)
      dialog.current.showModal();
  }, [activeKey]);

  function back() {
    dialog.current?.close();
    setActiveKey(null);
    setAssistance(null);
    setCollaboration(null);
  }

  const collaborationDialog = collaboration && (
    <CollaborationDialog
      projectId={projectId}
      runId={runId}
      draftStage={step}
      items={savedEntries}
      provider={provider}
      start={collaboration}
      drafts={entries.map((row) => ({
        key: row.key,
        kind: row.kind,
        title: row.title,
        body: row.body,
        chapter_count: row.chapter_count,
        modules: definitions[
          step === 2 && row.kind === "world" ? "constraints" : row.kind
        ]
          ? (row.modules ?? {})
          : null,
      }))}
      onApply={(result) => {
        for (const [key, row] of Object.entries(result.drafts ?? {})) {
          onEdit(key, {
            title: row.title,
            body: row.body,
            modules: row.modules ?? undefined,
            chapter_count: row.chapter_count ?? null,
          });
        }
      }}
      onClose={() => setCollaboration(null)}
    />
  );

  function fields(entry: GuideEntry) {
    const modules =
      definitions[
        step === 2 && entry.kind === "world" ? "constraints" : entry.kind
      ];
    const preview = [
      modules ? renderModules(modules, entry.modules ?? {}) : "",
      entry.body,
    ]
      .filter(Boolean)
      .join("\n\n");
    return (
      <div className="draft-fields">
        <div className="button-row">
          <button
            type="button"
            className="secondary"
            onClick={() => setAssistance({ key: entry.key, mode: "rewrite" })}
          >
            只重写这一条
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => setAssistance({ key: entry.key, mode: "discuss" })}
          >
            先讨论方案
          </button>
        </div>
        {assistance?.key === entry.key && (
          <RevisionPanel
            key={`${entry.key}:${assistance.mode}`}
            projectId={projectId}
            target={{ kind: "draft", run_id: runId, entry_key: entry.key }}
            content={{
              title: entry.title,
              body: entry.body,
              modules: modules ? (entry.modules ?? {}) : null,
              chapter_count: entry.chapter_count,
            }}
            fields={modules}
            provider={provider}
            mode={assistance.mode}
            applyLabel="应用到待审草案"
            onClose={() => setAssistance(null)}
            onCollaborate={(start) => {
              setAssistance(null);
              setCollaboration(start);
            }}
            onApply={(candidate) => {
              onEdit(entry.key, {
                body: candidate.body,
                modules: candidate.modules ?? entry.modules,
                chapter_count: candidate.chapter_count ?? entry.chapter_count,
              });
              setAssistance(null);
            }}
          />
        )}
        {preview && (
          <section className="proposal-markdown" aria-label="草案预览">
            <MarkdownContent text={preview} />
          </section>
        )}
        <details className="draft-source">
          <summary>编辑草案</summary>
          <div className="draft-fields">
            <label>
              草案标题
              <input
                value={entry.title}
                maxLength={300}
                onChange={(event) =>
                  onEdit(entry.key, { title: event.target.value })
                }
              />
            </label>
            {modules && (
              <WritingFields
                fields={modules}
                values={entry.modules ?? {}}
                onChange={(key, value) =>
                  onEdit(entry.key, {
                    modules: { ...entry.modules, [key]: value },
                  })
                }
              />
            )}
            {(!modules || entry.body) && (
              <label>
                {entry.kind === "manuscript"
                  ? "全章正文"
                  : modules
                    ? "原有说明"
                    : "草案内容"}
                <textarea
                  rows={entry.kind === "manuscript" ? 16 : 5}
                  value={entry.body}
                  onChange={(event) =>
                    onEdit(entry.key, { body: event.target.value })
                  }
                />
              </label>
            )}
            {step === 3 &&
              (entry.kind === "arc" || entry.chapter_count !== null) && (
                <label>
                  {mode === "extend_arc" ? "追加计划章数" : "预计章数"}
                  <input
                    type="number"
                    min={1}
                    max={100}
                    value={entry.chapter_count ?? ""}
                    onChange={(event) =>
                      onEdit(entry.key, {
                        chapter_count: event.target.value
                          ? Number(event.target.value)
                          : null,
                      })
                    }
                  />
                </label>
              )}
          </div>
        </details>
      </div>
    );
  }

  if (entries.length === 1)
    return (
      <>
        {fields(entries[0])}
        {collaborationDialog}
      </>
    );
  return (
    <>
      <ul className="draft-list" aria-label="待审条目">
        {entries.map((entry) => (
          <li key={entry.key}>
            <button type="button" onClick={() => setActiveKey(entry.key)}>
              <span className="muted">{entryLabel(entry)}</span>
              <span>{entry.title}</span>
              <ChevronRight size={17} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      {active && (
        <dialog
          ref={dialog}
          className="draft-dialog"
          aria-labelledby="draft-dialog-title"
          onCancel={(event) => {
            event.preventDefault();
            back();
          }}
        >
          <header>
            <div>
              <p className="muted">{entryLabel(active)}</p>
              <h2 id="draft-dialog-title">{active.title}</h2>
            </div>
            <button className="secondary" type="button" onClick={back}>
              返回列表
            </button>
          </header>
          <div className="draft-dialog-body" key={active.key}>
            {fields(active)}
          </div>
          <footer className="button-row">
            <button
              className="secondary"
              type="button"
              disabled={index < 1}
              onClick={() => {
                setAssistance(null);
                setActiveKey(entries[index - 1].key);
              }}
            >
              上一条
            </button>
            <button
              className="secondary"
              type="button"
              disabled={index === entries.length - 1}
              onClick={() => {
                setAssistance(null);
                setActiveKey(entries[index + 1].key);
              }}
            >
              下一条
            </button>
          </footer>
        </dialog>
      )}
      {collaborationDialog}
    </>
  );
}
