import React, {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  DndContext,
  PointerSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import { diffChars } from "diff";
import {
  BookOpen,
  Feather,
  Plus,
  Search,
  Settings,
  FolderOpen,
  ChevronRight,
  History,
  Download,
  Save,
  Sparkles,
  X,
  RotateCcw,
  Check,
  PanelRightClose,
  Layers,
  Trash2,
  ArrowUp,
  ArrowDown,
  Copy,
  Scissors,
  Merge,
  GripVertical,
  FileText,
  Users,
  Globe2,
  WandSparkles,
  ShieldCheck,
  CircleHelp,
} from "lucide-react";
import {
  api,
  input,
  restoreBackup,
  session,
  type Entity,
  type EntityInput,
  type Kind,
  type Project,
  type Session,
  type Flag,
  type Run,
  type Context,
  type TaskInput,
  type Proposal,
  type ProposalCandidate,
} from "./api";
import "./style.css";
import { AssetProperties } from "./AssetProperties";
import { StoryStateEditor } from "./StoryStateEditor";
import { RevisionDialog, type RevisionContent } from "./RevisionPanel";
import {
  CollaborationDialog,
  type CollaborationStart,
} from "./CollaborationDialog";
import { ConsistencyDialog, type ConsistencyView } from "./ConsistencyDialog";
import { MarkdownContent, looksLikeStructuredOutput } from "./MarkdownContent";
import {
  renderModules,
  WritingFields,
  type ModuleValues,
} from "./WritingFields";
import { ProviderSettings } from "./ProviderSettings";
import { ProjectFolders } from "./ProjectFolders";
import { DebugPanel } from "./DebugPanel";
import {
  AutoWriting,
  workflowIsGenerating,
  type WorkflowView,
} from "./AutoWriting";
import { reportBrowserError } from "./debug";
import {
  CONSTRAINT_STEP,
  GUIDE_STEPS,
  ProjectGuide,
  belongsToStep,
} from "./ProjectGuide";
const Editor = lazy(() =>
  import("./Editor").then((m) => ({ default: m.Editor })),
);
function proposalMarkdown(
  candidate: ProposalCandidate,
  fields?: Record<string, string>,
) {
  return [
    candidate.modules && fields ? renderModules(fields, candidate.modules) : "",
    candidate.body,
  ]
    .filter(Boolean)
    .join("\n\n");
}

function tasksFor(kind?: Kind): TaskInput["task"][] {
  switch (kind) {
    case "idea":
      return ["idea", "review"];
    case "world":
      return ["world", "review"];
    case "character":
      return ["character", "review"];
    case "chapter":
      return ["outline", "write", "review"];
    case "book":
    case "volume":
    case "arc":
    case "scene":
      return ["outline", "review"];
    case "manuscript":
      return ["write", "polish", "review", "extract"];
    default:
      return ["review"];
  }
}

const LABEL: Record<Kind, string> = {
  idea: "创意",
  world: "世界观",
  character: "人物",
  style: "文风",
  book: "总纲",
  volume: "卷纲",
  arc: "故事弧",
  chapter: "章节",
  scene: "场景",
  manuscript: "正文",
  state: "状态",
};
const TREE: Kind[] = ["book", "volume", "arc", "chapter", "scene"];
const ACTIVE = ["queued", "preparing", "running", "validating"];
const STATUS: Record<string, string> = {
  queued: "等待开始",
  running: "生成中",
  preparing: "准备上下文",
  validating: "校验输出",
  awaiting_review: "等待作者审核",
  completed: "已完成",
  cancelled: "已取消",
  failed: "失败",
  interrupted: "已中断",
  pending: "待审",
  applied: "已接受",
  rejected: "已拒绝",
};
const GROUPS: {
  id: string;
  label: string;
  icon: React.ReactNode;
  kinds: Kind[];
}[] = [
  {
    id: "idea",
    label: "创意与目标",
    icon: <Feather size={17} />,
    kinds: ["idea"],
  },
  {
    id: "world",
    label: "世界观",
    icon: <Globe2 size={17} />,
    kinds: ["world"],
  },
  {
    id: "character",
    label: "人物",
    icon: <Users size={17} />,
    kinds: ["character"],
  },
  { id: "outline", label: "故事大纲", icon: <Layers size={17} />, kinds: TREE },
  {
    id: "manuscript",
    label: "章节正文",
    icon: <FileText size={17} />,
    kinds: ["manuscript"],
  },
  {
    id: "style",
    label: "文风与范文",
    icon: <WandSparkles size={17} />,
    kinds: ["style"],
  },
  {
    id: "state",
    label: "章后状态",
    icon: <ShieldCheck size={17} />,
    kinds: ["state"],
  },
];

function TreeRow({
  entity,
  depth,
  selected,
  choose,
  flagged,
  remove,
  removeDisabled,
}: {
  entity: Entity;
  depth: number;
  selected: boolean;
  choose: () => void;
  flagged: boolean;
  remove: () => void;
  removeDisabled: boolean;
}) {
  const drag = useDraggable({ id: entity.id, disabled: entity.deleted }),
    drop = useDroppable({ id: entity.id, disabled: entity.deleted });
  const removeLabel = entity.deleted ? "彻底删除" : "移入回收站";
  return (
    <div
      ref={drop.setNodeRef}
      className={
        "tree-row " +
        (selected ? "selected " : "") +
        (drop.isOver ? "over" : "")
      }
      style={{ paddingLeft: 12 + depth * 16 }}
    >
      {!entity.deleted && (
        <span
          ref={drag.setNodeRef}
          {...drag.listeners}
          {...drag.attributes}
          className="drag-handle"
          aria-label={"拖动 " + entity.title}
        >
          <GripVertical size={13} />
        </span>
      )}
      <button className="tree-entry" onClick={choose} title={entity.title}>
        <span className="node-type">{LABEL[entity.kind].slice(0, 1)}</span>
        <span>{entity.title}</span>
        {flagged && <i className="flag-dot" />}
      </button>
      <button
        className="tree-remove"
        aria-label={`${removeLabel} ${entity.title}`}
        title={removeLabel}
        onClick={remove}
        disabled={removeDisabled}
      >
        {entity.deleted ? removeLabel : <Trash2 size={14} aria-hidden="true" />}
      </button>
    </div>
  );
}

export default function App() {
  const [ses, setSes] = useState<Session | null>(null),
    [projects, setProjects] = useState<Project[]>([]),
    [pid, setPid] = useState(""),
    [items, setItems] = useState<Entity[]>([]),
    [flags, setFlags] = useState<Flag[]>([]);
  const [selected, setSelected] = useState(""),
    [draft, setDraft] = useState<Entity | null>(null),
    [tab, setTab] = useState<"edit" | "preview" | "history">("edit");
  const [group, setGroup] = useState("outline"),
    [query, setQuery] = useState(""),
    [searchResults, setSearchResults] = useState<Entity[] | null>(null),
    [canonSearch, setCanonSearch] = useState(false),
    [trash, setTrash] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [workflowView, setWorkflowView] = useState<WorkflowView | null>(null);
  const [creatingConstraint, setCreatingConstraint] = useState(false);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [modal, setModal] = useState<string | null>(null),
    [modalText, setModalText] = useState(""),
    [modalKind, setModalKind] = useState<Kind>("chapter"),
    [modalTarget, setModalTarget] = useState("");
  const [right, setRight] = useState(true),
    [rightTab, setRightTab] = useState<
      "task" | "context" | "proposal" | "runs"
    >("task"),
    [taskChoice, setTaskChoice] = useState<{
      target: string;
      task: TaskInput["task"];
    } | null>(null),
    [instruction, setInstruction] = useState(""),
    [chosenProvider, setProvider] = useState<"mock" | "compatible" | null>(
      null,
    ),
    [model, setModel] = useState(""),
    [mockMode, setMockMode] = useState<TaskInput["mock_mode"]>("normal");
  const [discussEntry, setDiscussEntry] = useState<{
    id: string;
    revision: number;
    proposalId?: string;
  } | null>(null);
  const [collaboration, setCollaboration] = useState<CollaborationStart | null>(
    null,
  );
  const [consistencyOpen, setConsistencyOpen] = useState(false);
  const [consistency, setConsistency] = useState<ConsistencyView | null>(null);
  const openFindings =
    consistency?.findings.filter((row) => row.status === "open") ?? [];
  const findingEntries = new Set(
    openFindings.flatMap((row) => [
      row.anchor_id,
      ...row.evidence.map((e) => e.entry_id),
    ]),
  );
  const provider =
    chosenProvider ?? (ses?.provider.configured ? "compatible" : "mock");
  const allowedTasks = tasksFor(draft?.kind);
  const task =
    taskChoice &&
    taskChoice.target === draft?.id &&
    allowedTasks.includes(taskChoice.task)
      ? taskChoice.task
      : allowedTasks[0];
  const [prompt, setPrompt] = useState(""),
    [promptDefault, setPromptDefault] = useState(""),
    [promptRev, setPromptRev] = useState(0),
    [promptHistory, setPromptHistory] = useState<
      { revision: number; content: string }[]
    >([]),
    [promptEditing, setPromptEditing] = useState(false);
  const [context, setContext] = useState<Context | null>(null),
    [run, setRun] = useState<Run | null>(null),
    [runs, setRuns] = useState<
      { id: string; status: string; created_at: string }[]
    >([]),
    [proposalBody, setProposalBody] = useState(""),
    [proposalTitle, setProposalTitle] = useState(""),
    [proposalModules, setProposalModules] = useState<ModuleValues | null>(null);
  const [selection, setSelection] = useState<[number, number] | null>(null),
    [history, setHistory] = useState<Entity[]>([]),
    [oldRevision, setOldRevision] = useState<Entity | null>(null),
    [attributesText, setAttributesText] = useState("{}"),
    [budget, setBudget] = useState(12000),
    [outputLimit, setOutputLimit] = useState(4096);
  const [operations, setOperations] = useState<
      {
        id: string;
        kind: string;
        created_at: string;
        undone_by: string | null;
      }[]
    >([]),
    [lastOperation, setLastOperation] = useState("");
  const [conflict, setConflict] = useState<{
    server: Entity;
    local: Entity;
    base: Entity;
  } | null>(null);
  const restoreFile = useRef<HTMLInputElement>(null),
    importFile = useRef<HTMLInputElement>(null);
  const base = items.find((x) => x.id === selected);
  const dirty =
    !!draft &&
    !!base &&
    JSON.stringify(input(draft)) !== JSON.stringify(input(base));
  const project = projects.find((x) => x.id === pid);
  const guideStep = project?.guide_step ?? GUIDE_STEPS.length;
  const guided = guideOpen && guideStep < GUIDE_STEPS.length;
  const editingStage = guided && !!draft && !!belongsToStep(draft, guideStep);
  const activeWorkflow = workflowView?.workflow;
  const completedLegacy =
    activeWorkflow?.stage === GUIDE_STEPS.length &&
    !activeWorkflow.rolling_outline &&
    !!activeWorkflow.available_arcs?.length;
  const adoptingLegacy = completedLegacy && guideStep === 3;
  const centerAI =
    guided && (!draft || activeWorkflow?.stage === guideStep || adoptingLegacy);
  const prefix = "/projects/" + pid;
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 7 } }),
  );
  const current = useRef({ dirty, draft, pid });
  current.current = { dirty, draft, pid };
  // Fast Refresh reruns effects even when their dependencies have not changed.
  const bootstrapped = useRef(false);
  const loadedProject = useRef<string | null>(null);
  const loadedEntry = useRef<string | null>(null);
  const loadedPrompt = useRef<string | null>(null);
  const workflowRevision = useRef(0);
  const fail = (e: unknown) => {
    if (e instanceof Error && !("status" in e))
      reportBrowserError("workbench", e);
    setError(e instanceof Error ? e.message : String(e));
  };
  const guard = () => {
    if (!dirty) return true;
    if (!window.confirm("当前内容尚未保存。放弃未保存的修改并继续？"))
      return false;
    if (draft) localStorage.removeItem("novel:draft:" + pid + ":" + draft.id);
    return true;
  };
  const loadProjects = async () => {
    const value = await api<{ projects: Project[]; warnings: string[] }>(
      "/projects",
    );
    setProjects(value.projects);
    if (value.warnings.length) setError(value.warnings.join("\n"));
    return value.projects;
  };
  const refresh = useCallback(
    async (projectId = pid) => {
      if (!projectId) return;
      const value = await api<{ entities: Entity[]; review_flags: Flag[] }>(
        "/projects/" + projectId + "/entities",
      );
      if (current.current.pid !== projectId) return;
      setItems(value.entities);
      setFlags(value.review_flags);
      return value.entities;
    },
    [pid],
  );
  useEffect(() => {
    if (bootstrapped.current) return;
    bootstrapped.current = true;
    async function bootstrap(retries: number) {
      try {
        const s = await session();
        setSes(s);
        setModel(s.provider.model);
        const list = await loadProjects();
        const remembered = localStorage.getItem("novel:last-project");
        setPid(
          list.find((p) => p.id === remembered && !p.archived)?.id ||
            list.find((p) => !p.archived)?.id ||
            "",
        );
      } catch (error) {
        const unavailable =
          error instanceof TypeError ||
          (error instanceof Error &&
            "status" in error &&
            typeof error.status === "number" &&
            error.status >= 500);
        if (unavailable && retries > 0) {
          setTimeout(() => void bootstrap(retries - 1), 500);
          return;
        }
        bootstrapped.current = false;
        fail(error);
      }
    }
    void bootstrap(8);
  }, []);
  useEffect(() => {
    if (ses && !ses.writing_modules) session().then(setSes).catch(fail);
  }, [ses]);
  useEffect(() => {
    setConsistency(null);
    setConsistencyOpen(false);
    setCollaboration(null);
    if (!pid) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const value = await api<ConsistencyView>(
          "/projects/" + pid + "/consistency",
        );
        if (!stopped) setConsistency(value);
      } catch {
        // The debug backend can briefly restart while the workbench stays open.
      } finally {
        if (!stopped) timer = setTimeout(poll, 3500);
      }
    }
    void poll();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [pid]);
  useEffect(() => {
    if (loadedProject.current === pid) return;
    loadedProject.current = pid;
    setSelected("");
    setDraft(null);
    setRun(null);
    setContext(null);
    setSearchResults(null);
    setItems([]);
    setFlags([]);
    setRuns([]);
    setWorkflowView(null);
    if (!pid) {
      setGuideOpen(false);
      return;
    }
    localStorage.setItem("novel:last-project", pid);
    const savedStep = project?.guide_step ?? GUIDE_STEPS.length;
    const resume =
      savedStep < GUIDE_STEPS.length &&
      localStorage.getItem("novel:guide-hidden:" + pid) !== "1";
    setGuideOpen(resume);
    if (resume) setGroup(GUIDE_STEPS[savedStep].group);
    refresh(pid)
      .then((all) => {
        if (!all) return;
        const remembered = localStorage.getItem("novel:last-selected:" + pid);
        const found = resume
          ? all.find(
              (e) => e.id === remembered && belongsToStep(e, savedStep),
            ) || all.find((e) => belongsToStep(e, savedStep))
          : all.find((e) => e.id === remembered);
        if (found) setSelected(found.id);
      })
      .catch(fail);
    api<typeof runs>("/projects/" + pid + "/runs")
      .then((value) => {
        if (current.current.pid === pid) setRuns(value);
      })
      .catch(fail);
  }, [pid]);
  useEffect(() => {
    if (!pid) return;
    const revision = workflowRevision.current;
    api<WorkflowView>(`/projects/${pid}/workflow`)
      .then((value) => {
        if (
          current.current.pid === pid &&
          revision === workflowRevision.current
        )
          setWorkflowView(value);
      })
      .catch(fail);
  }, [pid]);
  useEffect(() => {
    const failed = workflowView?.run?.status === "failed";
    if (!pid || (!failed && !workflowIsGenerating(workflowView))) return;
    const interval = failed ? 3000 : 1200;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      const revision = workflowRevision.current;
      try {
        const value = await api<WorkflowView>(`/projects/${pid}/workflow`);
        if (
          stopped ||
          current.current.pid !== pid ||
          revision !== workflowRevision.current
        )
          return;
        setWorkflowView((previous) =>
          previous?.workflow?.run_id === value.workflow?.run_id
            ? value
            : value.workflow?.return_note
              ? value
              : previous,
        );
      } catch {
        // The development API can briefly disconnect while the backend reloads.
      } finally {
        if (!stopped) timer = setTimeout(poll, interval);
      }
    }
    timer = setTimeout(poll, 600);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [pid, activeWorkflow?.run_id, workflowView?.run?.status]);
  useEffect(() => {
    if (!activeWorkflow?.return_note || activeWorkflow.stage === guideStep)
      return;
    const stage = activeWorkflow.stage;
    setProjects((list) =>
      list.map((entry) =>
        entry.id === pid ? { ...entry, guide_step: stage } : entry,
      ),
    );
    if (guided && !dirty) {
      setSelected("");
      setDraft(null);
      setGroup(GUIDE_STEPS[stage].group);
    }
  }, [pid, activeWorkflow?.return_note, activeWorkflow?.stage]);
  useEffect(() => {
    const key = base ? `${pid}:${base.id}` : null;
    if (loadedEntry.current === key) return;
    loadedEntry.current = key;
    if (!base) return;
    localStorage.setItem("novel:last-selected:" + pid, base.id);
    setGroup(GROUPS.find((g) => g.kinds.includes(base.kind))?.id || "outline");
    setTrash(base.deleted);
    setDraft(structuredClone(base));
    setAttributesText(JSON.stringify(base.attributes || {}, null, 2));
    setSelection(null);
    setOldRevision(null);
    setContext(null);
    const recovery = localStorage.getItem("novel:draft:" + pid + ":" + base.id);
    if (recovery) {
      try {
        const saved = JSON.parse(recovery) as Entity;
        if (JSON.stringify(input(saved)) !== JSON.stringify(input(base))) {
          setNotice(
            "发现本地未保存草稿，可在“恢复草稿”中取回。版本不同时将先比较。",
          );
        }
      } catch {
        /* keep invalid cache for explicit clearing */
      }
    }
  }, [pid, selected, base?.id]);
  useEffect(() => {
    if (!draft || !dirty || draft.id !== selected) return;
    const key = "novel:draft:" + pid + ":" + draft.id;
    try {
      localStorage.setItem(key, JSON.stringify(draft));
    } catch {
      setError("浏览器草稿缓存已满，请手动保存到项目。");
    }
  }, [draft, dirty, pid, selected]);
  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      if (current.current.dirty) {
        event.preventDefault();
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, []);
  useEffect(() => {
    const key = pid ? `${pid}:${task}` : null;
    if (loadedPrompt.current === key) return;
    loadedPrompt.current = key;
    if (!key) return;
    api<{
      content: string;
      default: string;
      revision: number;
      versions: typeof promptHistory;
    }>(prefix + "/prompts/" + task)
      .then((p) => {
        if (loadedPrompt.current !== key) return;
        setPrompt(p.content);
        setPromptDefault(p.default);
        setPromptRev(p.revision);
        setPromptHistory(p.versions);
        setPromptEditing(false);
      })
      .catch(fail);
    setContext(null);
  }, [pid, task]);
  useEffect(() => {
    setContext(null);
  }, [
    instruction,
    provider,
    model,
    budget,
    outputLimit,
    selection,
    draft?.revision,
    draft?.body,
  ]);
  useEffect(() => {
    const first = run?.proposals.find((p) => p.status === "pending");
    if (first) {
      setProposalBody(first.payload.candidate.body);
      setProposalTitle(first.payload.candidate.title);
      setProposalModules(first.payload.candidate.modules ?? null);
      setRightTab("proposal");
    }
  }, [run?.id, run?.proposals[0]?.id]);
  useEffect(() => {
    if (!run || !ACTIVE.includes(run.status)) return;
    const url = prefix + "/runs/" + run.id;
    let source: EventSource;
    let retry: ReturnType<typeof setTimeout>;
    let attempts = 0;
    function connect() {
      source = new EventSource("/api" + url + "/events");
      source.onmessage = (event) => {
        attempts = 0;
        const value = JSON.parse(event.data) as Run;
        setRun(value);
        if (!ACTIVE.includes(value.status)) {
          source.close();
          api<typeof runs>(prefix + "/runs")
            .then(setRuns)
            .catch(fail);
        }
      };
      source.onerror = () => {
        source.close();
        if (++attempts <= 20) retry = setTimeout(connect, 1500);
        else api<Run>(url).then(setRun).catch(fail);
      };
    }
    connect();
    return () => {
      clearTimeout(retry);
      source.close();
    };
  }, [run?.id, pid]);
  useEffect(() => {
    if (tab === "history" && selected && pid)
      api<Entity[]>(prefix + "/entities/" + selected + "/history")
        .then(setHistory)
        .catch(fail);
  }, [tab, selected, base?.revision]);
  const choose = (entity: Entity) => {
    if (!guard()) return false;
    if (entity.id !== selected) {
      setTaskChoice(null);
      setRightTab("task");
      setContext(null);
      setError("");
      setDiscussEntry(null);
    }
    if (guided && (activeWorkflow || !belongsToStep(entity, guideStep)))
      toggleGuide(false);
    setSelected(entity.id);
    setTab("edit");
    if (entity.deleted) setTrash(true);
    else
      setGroup(
        GROUPS.find((g) => g.kinds.includes(entity.kind))?.id || "outline",
      );
    return true;
  };
  const adopt = async (
    result: { entities: Entity[]; operation_id?: string },
    focus?: string,
  ) => {
    if (result.operation_id) setLastOperation(result.operation_id);
    const all = await refresh();
    const key = focus || draft?.id;
    const latest = all?.find((x) => x.id === key);
    if (latest) {
      if (latest.id !== selected) setTab("edit");
      setSelected(latest.id);
      setDraft(latest);
      setAttributesText(JSON.stringify(latest.attributes, null, 2));
      localStorage.removeItem("novel:draft:" + pid + ":" + latest.id);
    }
    setContext(null);
    return all;
  };
  const save = async () => {
    if (!draft) return false;
    setBusy(true);
    setError("");
    try {
      const attributes = JSON.parse(attributesText);
      if (
        !attributes ||
        Array.isArray(attributes) ||
        typeof attributes !== "object"
      )
        throw new Error("属性必须是 JSON 对象");
      const result = await api<{ entities: Entity[]; operation_id: string }>(
        prefix + "/entities/" + draft.id,
        "PUT",
        { ...input(draft), attributes, expected_revision: draft.revision },
      );
      await adopt(result);
      setNotice("已保存到本地项目");
      return true;
    } catch (e) {
      fail(e);
      if ((e as { status?: number }).status === 409 && base) {
        const server = await api<Entity>(prefix + "/entities/" + draft.id);
        setConflict({ server, local: draft, base });
        setModal("conflict");
      }
      return false;
    } finally {
      setBusy(false);
    }
  };
  const action = async (fn: () => Promise<void>) => {
    setError("");
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const removeEntity = (entity: Entity) => {
    if (busy || (selected === entity.id && dirty)) return;
    const confirmation = entity.deleted
      ? `彻底删除「${entity.title}」？条目、历史版本和相关生成记录将从当前项目移除，此操作无法撤销。`
      : `将「${entity.title}」移入回收站？子条目会上移，关联正文会保留为未归属。`;
    if (!window.confirm(confirmation)) return;
    void action(async () => {
      const path = `${prefix}/entities/${entity.id}/${entity.deleted ? "purge" : "delete"}`;
      const value = await api<{
        entities: Entity[];
        operation_id?: string;
        purged_run_ids?: string[];
      }>(path, "POST", { expected_revision: entity.revision });
      if (entity.deleted)
        localStorage.removeItem(`novel:draft:${pid}:${entity.id}`);
      if (entity.deleted) {
        const prefix = "novel:collaboration:" + pid + ":";
        for (const key of Object.keys(localStorage)) {
          const cached = localStorage.getItem(key);
          if (
            key.startsWith(prefix) &&
            (cached?.includes(entity.id) || cached?.includes(entity.title))
          )
            localStorage.removeItem(key);
        }
      }
      if (localStorage.getItem(`novel:last-selected:${pid}`) === entity.id)
        localStorage.removeItem(`novel:last-selected:${pid}`);
      if (current.current.pid !== pid) return;
      if (current.current.draft?.id === entity.id) {
        setSelected("");
        setDraft(null);
        setOldRevision(null);
        setHistory([]);
      } else if (!current.current.dirty) {
        const updated = value.entities.find(
          (item) => item.id === current.current.draft?.id,
        );
        if (updated) {
          setDraft(updated);
          setAttributesText(JSON.stringify(updated.attributes, null, 2));
        }
      }
      setSearchResults(
        (results) => results?.filter((item) => item.id !== entity.id) ?? null,
      );
      setLastOperation(value.operation_id || "");
      setContext(null);
      await refresh();
      if (entity.deleted) {
        const removedRuns = new Set(value.purged_run_ids);
        setRuns((previous) =>
          previous.filter((item) => !removedRuns.has(item.id)),
        );
        setRun((previous) =>
          previous && removedRuns.has(previous.id) ? null : previous,
        );
      }
      if (entity.deleted || TREE.includes(entity.kind)) {
        workflowRevision.current += 1;
        const updated = await api<WorkflowView>(prefix + "/workflow");
        if (current.current.pid === pid) setWorkflowView(updated);
      }
      setNotice(entity.deleted ? "条目已彻底删除" : "条目已移入回收站");
    });
  };
  const mutate = async (suffix: string, payload: unknown) => {
    if (!draft || dirty)
      throw new Error("请先保存当前内容，再执行结构或版本操作");
    const result = await api<{ entities: Entity[]; operation_id: string }>(
      prefix + "/entities/" + draft.id + "/" + suffix,
      "POST",
      payload,
    );
    await adopt(result);
  };
  const request = (): TaskInput => {
    if (!draft) throw new Error("请先选择条目");
    if (dirty) throw new Error("请先保存当前内容，再生成或预览上下文");
    if (prompt !== (promptHistory[0]?.content || promptDefault))
      throw new Error("任务 Prompt 有未保存的修改，请先保存为新版本。");
    return {
      task,
      target_id: draft.id,
      expected_revision: draft.revision,
      instruction,
      provider,
      model,
      mock_mode: mockMode,
      selection: task === "polish" ? selection : null,
      max_context_tokens: budget,
      max_output_tokens: outputLimit,
    };
  };
  const start = () =>
    action(async () => {
      const value = await api<Run>(prefix + "/runs", "POST", request());
      setRun(value);
      setContext(value.context);
      setRightTab("proposal");
    });
  const showDialog = (type: string) => {
    setModal(type);
    setModalText(type === "rename-project" ? project?.title || "" : "");
    setModalTarget("");
    if (type === "create") {
      setCreatingConstraint(false);
      setModalKind(GROUPS.find((g) => g.id === group)?.kinds[0] || "world");
    }
  };
  const doDialog = () =>
    action(async () => {
      if (modal === "project") {
        if (!guard()) return;
        const p = await api<Project>("/projects", "POST", { title: modalText });
        await loadProjects();
        setPid(p.id);
        setGroup("idea");
      } else if (modal === "rename-project") {
        await api(prefix, "PATCH", { title: modalText });
        await loadProjects();
      } else if (modal === "create") {
        if (!guard()) return;
        const payload: EntityInput = {
          kind: modalKind,
          title: modalText,
          body: "",
          status: "Draft",
          order: 0,
          finalized: false,
          deleted: false,
          attributes:
            creatingConstraint && modalKind === "world"
              ? { guide_role: "outline_constraints", core: true }
              : {},
          parent_id: modalTarget || null,
          chapter_id:
            modalKind === "manuscript"
              ? draft?.kind === "chapter"
                ? draft.id
                : null
              : null,
        };
        if (modalKind === "manuscript" && modalTarget) {
          payload.chapter_id = modalTarget;
          payload.parent_id = null;
        }
        const value = await api<{ entities: Entity[]; operation_id: string }>(
          prefix + "/entities",
          "POST",
          payload,
        );
        await adopt(value, value.entities[0].id);
        if (
          guided &&
          (activeWorkflow || !belongsToStep(value.entities[0], guideStep))
        )
          toggleGuide(false);
        setGroup(GROUPS.find((g) => g.kinds.includes(modalKind))!.id);
        setTrash(false);
      } else if (modal === "split" && draft) {
        const point =
          selection?.[0] ?? Math.floor(Array.from(draft.body).length / 2);
        await mutate("split", {
          expected_revision: draft.revision,
          offset: point,
          title: modalText,
        });
      } else if (modal === "merge" && draft) {
        const other = items.find((x) => x.id === modalTarget);
        if (!other) throw new Error("请选择要合并的条目");
        await mutate("merge", {
          expected_revision: draft.revision,
          other_id: other.id,
          other_revision: other.revision,
        });
      } else if (modal === "move" && draft) {
        await move(draft, modalTarget || null);
      }
      setModal(null);
      setNotice("操作已完成");
    });
  const move = async (
    entity: Entity,
    parent: string | null,
    before: string | null = null,
  ) => {
    if (dirty) throw new Error("请先保存再移动");
    const value = await api<{ entities: Entity[]; operation_id: string }>(
      prefix + "/entities/" + entity.id + "/move",
      "POST",
      {
        expected_revision: entity.revision,
        parent_id: parent,
        before_id: before,
        expected_revisions: Object.fromEntries(
          items.map((x) => [x.id, x.revision]),
        ),
      },
    );
    await adopt(value, entity.id);
  };
  const toggleGuide = (open: boolean) => {
    setGuideOpen(open);
    if (!pid) return;
    if (open) localStorage.removeItem("novel:guide-hidden:" + pid);
    else localStorage.setItem("novel:guide-hidden:" + pid, "1");
  };
  const openGuideStep = (step: number, saveBeforeAdvance = false) => {
    if (busy || !pid) return;
    if (guided && step === guideStep && !saveBeforeAdvance) return;
    void (async () => {
      if (saveBeforeAdvance ? dirty && !(await save()) : !guard()) return;
      await action(async () => {
        const updated = await api<Project>(prefix, "PATCH", {
          guide_step: step,
        });
        if (current.current.pid !== pid) return;
        setProjects((list) =>
          list.map((entry) => (entry.id === pid ? updated : entry)),
        );
        if (step === GUIDE_STEPS.length) {
          toggleGuide(false);
          setNotice("已完成创作引导");
          return;
        }
        toggleGuide(true);
        setGroup(GUIDE_STEPS[step].group);
        setTrash(false);
        setSearchResults(null);
        setTab("edit");
        const next = items.find((entry) => belongsToStep(entry, step));
        setSelected(next?.id || "");
        if (!next) setDraft(null);
      });
    })().catch(fail);
  };
  const createGuidedEntry = (kind: Kind, label: string) => {
    showDialog("create");
    setModalKind(kind);
    if (guideStep === CONSTRAINT_STEP) {
      setCreatingConstraint(true);
      setModalText(label);
    }
    if (kind === "manuscript") {
      const chapters = items.filter(
        (entry) => entry.kind === "chapter" && !entry.deleted,
      );
      const chapter =
        chapters.find((entry) => entry.status === "Canon") || chapters[0];
      if (chapter) setModalTarget(chapter.id);
    }
  };
  const updateWorkflow = async (value: WorkflowView) => {
    if (current.current.pid !== pid) return;
    workflowRevision.current += 1;
    setWorkflowView(value);
    const state = value.workflow;
    if (!state) return;
    if (value.updated_ids?.length) await refresh();
    if (!value.accepted_ids && state.stage === guideStep) return;
    setProjects((list) =>
      list.map((entry) =>
        entry.id === pid ? { ...entry, guide_step: state.stage } : entry,
      ),
    );
    const all = await refresh();
    if (!all) return;
    if (state.stage === GUIDE_STEPS.length || state.paused) {
      toggleGuide(false);
      const entry = all.find((item) => item.id === value.accepted_ids?.[0]);
      if (entry) {
        setSelected(entry.id);
        setGroup(GROUPS.find((group) => group.kinds.includes(entry.kind))!.id);
        setTab("edit");
      }
      if (state.stage === GUIDE_STEPS.length) setNotice("全书正文已完成审核");
    } else {
      setSelected("");
      setDraft(null);
      setGroup(GUIDE_STEPS[state.stage].group);
      toggleGuide(true);
    }
  };
  const moveBy = (delta: number) =>
    action(async () => {
      if (!draft) return;
      const siblings = items
        .filter(
          (x) =>
            !x.deleted &&
            x.parent_id === draft.parent_id &&
            (TREE.includes(draft.kind)
              ? TREE.includes(x.kind)
              : x.kind === draft.kind),
        )
        .sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
      const at = siblings.findIndex((x) => x.id === draft.id),
        to = at + delta;
      if (to < 0 || to >= siblings.length) return;
      await move(
        draft,
        draft.parent_id || null,
        delta < 0 ? siblings[to].id : siblings[to + 1]?.id || null,
      );
    });
  const onDragEnd = (event: DragEndEvent) => {
    const a = items.find((x) => x.id === event.active.id),
      b = items.find((x) => x.id === event.over?.id);
    if (!a || !b || a.id === b.id) return;
    action(async () => {
      await move(a, b.parent_id || null, b.id);
      setNotice("已移动到目标条目之前；更换父节点可使用“移动到”");
    });
  };
  const pending = run?.proposals.find((p) => p.status === "pending");
  const proposalFields = run?.context.proposal_fields;
  const editedProposalMarkdown = proposalMarkdown(
    {
      title: proposalTitle,
      body: proposalBody,
      modules: proposalModules ?? undefined,
    },
    proposalFields,
  );
  const outputPreview =
    run?.recovery_preview ??
    run?.output_preview ??
    run?.proposals[0]?.payload.candidate;
  const decide = (proposal: Proposal, accept: boolean) =>
    action(async () => {
      if (dirty) throw new Error("请先保存或放弃编辑器草稿，再处理提案");
      const value = await api<{ entities?: Entity[]; operation_id?: string }>(
        prefix + "/proposals/" + proposal.id + "/decide",
        "POST",
        {
          action: accept ? "accept" : "reject",
          body: proposalBody,
          title: proposalTitle,
          modules: proposalModules,
        },
      );
      if (value.entities)
        await adopt(
          { entities: value.entities, operation_id: value.operation_id },
          value.entities[0].id,
        );
      setRun(await api<Run>(prefix + "/runs/" + run!.id));
      setNotice(
        accept
          ? "提案已接受；仍可手动修改与查看历史"
          : "提案已拒绝，正式内容未变",
      );
    });
  const search = () =>
    action(async () => {
      setSearchResults(
        await api<Entity[]>(
          prefix +
            "/search?q=" +
            encodeURIComponent(query) +
            "&canon_only=" +
            canonSearch,
        ),
      );
    });
  const rows = useMemo(() => {
    if (searchResults) return searchResults;
    const kinds = GROUPS.find((g) => g.id === group)?.kinds || [];
    const visible = items.filter((x) =>
      trash ? x.deleted : !x.deleted && kinds.includes(x.kind),
    );
    const result: { entity: Entity; depth: number }[] = [];
    const walk = (parent: string | null, depth: number) => {
      for (const entity of visible
        .filter(
          (x) =>
            x.parent_id === parent ||
            (!visible.some((p) => p.id === x.parent_id) && parent === null),
        )
        .sort((a, b) => a.order - b.order || a.id.localeCompare(b.id))) {
        result.push({ entity, depth });
        walk(entity.id, depth + 1);
      }
    };
    if (trash) return visible.map((entity) => ({ entity, depth: 0 }));
    walk(null, 0);
    return result;
  }, [items, group, trash, searchResults]);
  const rowList = (
    searchResults ? searchResults.map((entity) => ({ entity, depth: 0 })) : rows
  ) as { entity: Entity; depth: number }[];
  const flagged = flags.filter((f) => f.target_id === selected);
  const moduleKind =
    draft?.kind === "world" &&
    draft.attributes?.guide_role === "outline_constraints"
      ? "constraints"
      : draft?.kind;
  const editorFields = (moduleKind && ses?.writing_modules?.[moduleKind]) || {};
  const savedModules = draft?.attributes?.writing_modules;
  const editorModules =
    Object.keys(editorFields).length &&
    savedModules &&
    typeof savedModules === "object" &&
    !Array.isArray(savedModules)
      ? (savedModules as ModuleValues)
      : null;
  const rendered = editorModules
    ? renderModules(editorFields, editorModules)
    : "";
  const editorExtra =
    draft?.body === rendered
      ? ""
      : rendered && draft?.body.startsWith(`${rendered}\n\n`)
        ? draft.body.slice(rendered.length + 2)
        : (draft?.body ?? "");
  const updateEditorModules = (values: ModuleValues, extra: string) => {
    if (!draft) return;
    const attributes = { ...draft.attributes, writing_modules: values };
    setDraft({
      ...draft,
      attributes,
      body: [renderModules(editorFields, values), extra]
        .filter(Boolean)
        .join("\n\n"),
    });
    setAttributesText(JSON.stringify(attributes, null, 2));
  };
  const applyDiscussedRevision = (candidate: RevisionContent) => {
    if (
      !draft ||
      draft.id !== discussEntry?.id ||
      draft.revision !== discussEntry.revision
    )
      return;
    if (discussEntry.proposalId) {
      if (pending?.id !== discussEntry.proposalId) return;
      setProposalBody(candidate.body);
      setProposalModules(candidate.modules ?? proposalModules);
      setDiscussEntry(null);
      return;
    }
    const attributes = {
      ...draft.attributes,
      ...(candidate.modules && { writing_modules: candidate.modules }),
      ...(candidate.chapter_count != null &&
        candidate.chapter_count !== draft.attributes?.planned_chapters && {
          planned_chapters: candidate.chapter_count,
        }),
    };
    const body = candidate.modules
      ? [renderModules(editorFields, candidate.modules), candidate.body]
          .filter(Boolean)
          .join("\n\n")
      : candidate.body;
    setDraft({ ...draft, body, attributes });
    setAttributesText(JSON.stringify(attributes, null, 2));
    setTab("edit");
    setDiscussEntry(null);
    setNotice("修改提案已放入编辑器，可以继续修改并保存。");
  };
  const download = (format: string) =>
    window.open(
      "/api" + prefix + (format === "backup" ? "/backup" : "/export/" + format),
      "_blank",
      "noopener",
    );
  return (
    <div className={"app " + (!right || centerAI ? "right-hidden" : "")}>
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark">
            <Feather size={22} />
          </span>
          <strong>墨间</strong>
          <span className="brand-divider" />
          小说工作台 <span className="alpha">本地 · 预览版</span>
        </div>
        <div className="project-switch">
          <button
            className="icon-btn"
            title="管理项目文件夹"
            aria-label="管理项目文件夹"
            onClick={() => setModal("project-folders")}
          >
            <FolderOpen size={17} />
          </button>
          <select
            aria-label="当前项目"
            value={pid}
            onChange={(e) => {
              if (guard()) setPid(e.target.value);
            }}
          >
            <option value="">选择项目</option>
            {projects
              .filter((p) => !p.archived)
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
          </select>
          <button
            className="icon-btn"
            title="新建项目"
            onClick={() => showDialog("project")}
          >
            <Plus size={16} />
          </button>
        </div>
        <div className="top-actions">
          <button
            className="secondary project-agent-button"
            disabled={!pid}
            onClick={() =>
              setCollaboration({
                focusId: draft?.deleted ? undefined : draft?.id,
              })
            }
          >
            AI 联动修改
          </button>
          <button
            className="secondary project-agent-button"
            disabled={!pid}
            onClick={() => setConsistencyOpen(true)}
          >
            一致性检查
            {openFindings.length > 0 && (
              <span className="consistency-count">{openFindings.length}</span>
            )}
          </button>
          <span className="local-dot" />
          数据保存在本机
          <button
            className="icon-btn"
            title="项目设置与备份"
            onClick={() => setModal("settings")}
          >
            <Settings size={18} />
          </button>
        </div>
      </header>
      <aside className="sidebar">
        <div className="side-top">
          <span className="eyebrow">创作空间</span>
          <button
            className="icon-btn"
            title="新建条目"
            disabled={!pid}
            onClick={() => showDialog("create")}
          >
            <Plus size={17} />
          </button>
        </div>
        <nav aria-label="创作目录">
          {pid && (
            <button
              className={"nav-item " + (guided ? "active" : "")}
              onClick={() =>
                openGuideStep(
                  completedLegacy
                    ? 3
                    : activeWorkflow &&
                        activeWorkflow.stage < GUIDE_STEPS.length
                      ? activeWorkflow.stage
                      : guideStep < GUIDE_STEPS.length
                        ? guideStep
                        : 0,
                )
              }
              disabled={busy}
            >
              <BookOpen size={17} />
              <span>创作引导</span>
            </button>
          )}
          {GROUPS.map((g) => (
            <button
              key={g.id}
              className={
                "nav-item " + (!trash && group === g.id ? "active" : "")
              }
              onClick={() => {
                if (!draft || !g.kinds.includes(draft.kind) || draft.deleted) {
                  if (!guard()) return;
                  const first = items.find(
                    (entry) => !entry.deleted && g.kinds.includes(entry.kind),
                  );
                  setSelected(first?.id || "");
                  if (!first) setDraft(null);
                  setTab("edit");
                }
                toggleGuide(false);
                setGroup(g.id);
                setTrash(false);
                setSearchResults(null);
              }}
            >
              {g.icon}
              <span>{g.label}</span>
              <small>
                {items.filter((x) => !x.deleted && g.kinds.includes(x.kind))
                  .length || ""}
              </small>
            </button>
          ))}
        </nav>
        <div className="side-divider" />
        <div className="tree-heading">
          <span>
            {searchResults
              ? "搜索结果"
              : trash
                ? "回收站"
                : GROUPS.find((g) => g.id === group)?.label}
          </span>
          <span>{rowList.length}</span>
        </div>
        <div className="search-box">
          <Search size={14} />
          <input
            aria-label="搜索资料"
            placeholder="搜索全书资料…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && search()}
          />
          <button onClick={search} disabled={!pid} title="搜索">
            <ChevronRight size={15} />
          </button>
        </div>
        {query && (
          <label className="small-check">
            <input
              type="checkbox"
              checked={canonSearch}
              onChange={(e) => setCanonSearch(e.target.checked)}
            />
            只搜索正式资料
          </label>
        )}
        {searchResults && (
          <button className="text-btn" onClick={() => setSearchResults(null)}>
            返回目录
          </button>
        )}
        <DndContext sensors={sensors} onDragEnd={onDragEnd}>
          <div className="tree-list">
            {rowList.map(({ entity, depth }) => (
              <TreeRow
                key={entity.id}
                entity={entity}
                depth={depth}
                selected={selected === entity.id}
                choose={() => choose(entity)}
                flagged={
                  findingEntries.has(entity.id) ||
                  flags.some((f) => f.target_id === entity.id)
                }
                remove={() => removeEntity(entity)}
                removeDisabled={busy || (selected === entity.id && dirty)}
              />
            ))}
            {!rowList.length && (
              <div className="tree-empty">
                {pid
                  ? "还没有条目。\n点击 ＋，从任意一处开始。"
                  : "新建一个项目，开始创作。"}
              </div>
            )}
          </div>
        </DndContext>
        <div className="sidebar-bottom">
          <button
            onClick={() => {
              setTrash(!trash);
              setSearchResults(null);
            }}
          >
            <Trash2 size={15} />
            回收站
          </button>
          <button
            onClick={() =>
              action(async () => {
                setOperations(await api(prefix + "/operations"));
                setModal("operations");
              })
            }
            disabled={!pid}
          >
            <History size={15} />
            操作记录
          </button>
          <div className="offline-note">
            <ShieldCheck size={14} />
            无需配置 AI，也能自由写作
          </div>
        </div>
      </aside>
      <main className="workspace">
        <div className="workspace-top">
          <div className="breadcrumb">
            {project?.title || "你的创作空间"}
            <ChevronRight size={13} />
            {draft
              ? LABEL[draft.kind]
              : guided
                ? GUIDE_STEPS[guideStep].title
                : "欢迎"}
          </div>
          <button
            className="icon-btn"
            title={right ? "收起助手" : "展开助手"}
            onClick={() => setRight(!right)}
          >
            <PanelRightClose size={17} />
          </button>
        </div>
        {error && (
          <div className="banner error" role="alert">
            <span>{error}</span>
            <button aria-label="关闭错误" onClick={() => setError("")}>
              <X size={16} />
            </button>
          </div>
        )}
        {notice && (
          <div className="banner notice">
            <span>{notice}</span>
            {draft &&
              localStorage.getItem("novel:draft:" + pid + ":" + draft.id) && (
                <button
                  onClick={() => {
                    const cache = localStorage.getItem(
                      "novel:draft:" + pid + ":" + draft.id,
                    );
                    if (cache) {
                      const value = JSON.parse(cache) as Entity;
                      if (value.revision !== draft.revision) {
                        setConflict({
                          server: draft,
                          local: value,
                          base: value,
                        });
                        setModal("conflict");
                      } else {
                        setDraft(value);
                        setAttributesText(
                          JSON.stringify(value.attributes || {}, null, 2),
                        );
                        setNotice("已恢复本地草稿，请检查后保存");
                      }
                    }
                  }}
                >
                  恢复草稿
                </button>
              )}
            <button aria-label="关闭提示" onClick={() => setNotice("")}>
              <X size={14} />
            </button>
          </div>
        )}
        {guided && (
          <ProjectGuide
            step={guideStep}
            items={items}
            editing={editingStage}
            dirty={dirty}
            busy={busy}
            automated={!!activeWorkflow}
            previewOutline={
              guideStep === 3 && activeWorkflow?.outline_mode === "preview"
            }
            onStep={(step) => openGuideStep(step)}
            onNext={() => openGuideStep(guideStep + 1, editingStage)}
            onCreate={createGuidedEntry}
            onSelect={choose}
            onClose={() => toggleGuide(false)}
            onAutomate={() => {
              if (!guard()) return;
              setSelected("");
              setDraft(null);
            }}
          />
        )}
        {centerAI &&
          activeWorkflow &&
          activeWorkflow.stage !== guideStep &&
          !adoptingLegacy && (
            <div className="auto-writing">
              <button
                className="secondary"
                onClick={() =>
                  openGuideStep(
                    activeWorkflow.stage < GUIDE_STEPS.length
                      ? activeWorkflow.stage
                      : 6,
                  )
                }
              >
                {activeWorkflow.stage < GUIDE_STEPS.length
                  ? "回到自动创作"
                  : "查看已完成的正文"}
              </button>
            </div>
          )}
        {pid && (
          <AutoWriting
            key={pid}
            projectId={pid}
            step={guideStep}
            view={workflowView}
            visible={centerAI}
            configured={!!ses?.provider.configured}
            moduleFields={ses?.writing_modules ?? {}}
            savedEntries={items}
            onSettings={() => setModal("settings")}
            onUpdate={updateWorkflow}
          />
        )}
        {!draft || centerAI ? (
          guided ? null : (
            <div className="welcome">
              <div className="welcome-art">
                <BookOpen size={54} strokeWidth={1} />
                <span>一卷未竟，万象待生。</span>
              </div>
              <span className="eyebrow">THE AUTHOR HAS THE LAST WORD</span>
              <h1>故事从你的选择开始</h1>
              <p>
                设定可以慢慢补全，大纲可以随时改写。
                <br />
                你始终拥有每一个字的决定权。
              </p>
              <button
                className="primary"
                onClick={() => showDialog(pid ? "create" : "project")}
              >
                <Plus size={16} />
                {pid ? "创建第一个条目" : "新建小说项目"}
              </button>
              <div className="welcome-steps">
                <span>01 自由构思</span>
                <span>02 编排故事</span>
                <span>03 书写与推敲</span>
              </div>
            </div>
          )
        ) : (
          <>
            <div className="document-heading">
              <div className="document-meta">
                <span className="kind-pill">{LABEL[draft.kind]}</span>
                <span>r{draft.revision}</span>
                {draft.finalized && <span className="final-pill">已定稿</span>}
                {draft.deleted && <span className="danger-text">回收站</span>}
              </div>
              <input
                className="document-title"
                aria-label="条目标题"
                value={draft.title}
                onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                placeholder="未命名条目"
              />
              <div className="document-subline">
                <span>
                  {draft.deleted
                    ? "历史仍保留，可恢复条目"
                    : "自由编辑 · 每次保存都会留下版本"}
                </span>
                <span className={"save-status " + (dirty ? "dirty" : "")}>
                  {dirty ? "● 未保存的修改" : "✓ 已保存到本机"}
                </span>
              </div>
            </div>
            {flagged.length > 0 && (
              <div className="review-banner">
                <span>
                  待复核：{flagged[0].reason}
                  {flagged.length > 1 ? ` 等 ${flagged.length} 项` : ""}
                </span>
                <button
                  onClick={() =>
                    action(async () => {
                      await api(
                        prefix + "/review-flags/" + draft.id + "/resolve",
                        "POST",
                      );
                      await refresh();
                    })
                  }
                >
                  我已复核
                </button>
              </div>
            )}
            <div className="document-toolbar">
              <div className="tabs">
                {(["edit", "preview", "history"] as const).map((t) => (
                  <button
                    key={t}
                    className={tab === t ? "active" : ""}
                    onClick={() => setTab(t)}
                  >
                    {
                      {
                        edit: "编辑",
                        preview: "阅读预览",
                        history: "版本历史",
                      }[t]
                    }
                  </button>
                ))}
              </div>
              <div className="toolbar-actions">
                <select
                  aria-label="资料状态"
                  value={draft.status}
                  onChange={(e) =>
                    setDraft({
                      ...draft,
                      status: e.target.value as Entity["status"],
                    })
                  }
                >
                  {[
                    ["Draft", "草案"],
                    ["Provisional", "暂定"],
                    ["Canon", "正式"],
                    ["Deprecated", "废弃"],
                  ].map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
                <button
                  className="primary compact"
                  onClick={save}
                  disabled={busy || !dirty || draft.deleted}
                >
                  <Save size={14} />
                  保存
                </button>
              </div>
            </div>
            <div className="document-content" key={draft.id}>
              {tab === "edit" && (
                <StoryStateEditor
                  entity={draft}
                  items={items}
                  onChange={(attributes) => {
                    setDraft({ ...draft, attributes });
                    setAttributesText(JSON.stringify(attributes, null, 2));
                  }}
                />
              )}
              {tab === "edit" && editorModules && (
                <div className="editor-modules">
                  <WritingFields
                    fields={editorFields}
                    values={editorModules}
                    onChange={(key, value) =>
                      updateEditorModules(
                        { ...editorModules, [key]: value },
                        editorExtra,
                      )
                    }
                  />
                  {draft.kind === "arc" && (
                    <label>
                      预计章数
                      <input
                        type="number"
                        min={1}
                        max={100}
                        value={String(draft.attributes?.planned_chapters ?? "")}
                        onChange={(event) => {
                          const attributes = { ...draft.attributes };
                          if (event.target.value)
                            attributes.planned_chapters = Number(
                              event.target.value,
                            );
                          else delete attributes.planned_chapters;
                          setDraft({ ...draft, attributes });
                          setAttributesText(
                            JSON.stringify(attributes, null, 2),
                          );
                        }}
                      />
                    </label>
                  )}
                  {editorExtra && (
                    <label>
                      补充内容
                      <textarea
                        rows={5}
                        value={editorExtra}
                        onChange={(event) =>
                          updateEditorModules(editorModules, event.target.value)
                        }
                      />
                    </label>
                  )}
                </div>
              )}
              {tab === "edit" && !editorModules && (
                <Suspense fallback={<p className="muted">正在打开编辑器…</p>}>
                  {Object.keys(editorFields).length > 0 && (
                    <button
                      className="text-btn module-switch"
                      onClick={() => updateEditorModules({}, draft.body)}
                    >
                      使用条目模块
                    </button>
                  )}
                  <Editor
                    key={draft.id}
                    value={draft.body}
                    onChange={(body) =>
                      setDraft((d) => (d ? { ...d, body } : d))
                    }
                    onSelect={setSelection}
                  />
                </Suspense>
              )}
              {tab === "preview" && (
                <article className="prose">
                  <MarkdownContent
                    allowImages
                    text={
                      draft.body || "这里还没有正文。切换到编辑，写下第一句话。"
                    }
                  />
                </article>
              )}
              {tab === "edit" && (
                <details className="editor-options">
                  <summary>高级设置与关联</summary>
                  <div className="property-panel">
                    <h3>结构与引用</h3>
                    <label>
                      所属条目
                      <select
                        value={draft.parent_id || ""}
                        onChange={(e) =>
                          setDraft({
                            ...draft,
                            parent_id: e.target.value || null,
                          })
                        }
                      >
                        <option value="">根目录</option>
                        {items
                          .filter(
                            (x) =>
                              !x.deleted &&
                              x.id !== draft.id &&
                              (TREE.includes(draft.kind)
                                ? TREE.includes(x.kind) &&
                                  TREE.indexOf(x.kind) <
                                    TREE.indexOf(draft.kind)
                                : x.kind === draft.kind),
                          )
                          .map((x) => (
                            <option key={x.id} value={x.id}>
                              {LABEL[x.kind]} · {x.title}
                            </option>
                          ))}
                      </select>
                    </label>
                    {["manuscript", "state"].includes(draft.kind) && (
                      <label>
                        关联章节
                        <select
                          value={draft.chapter_id || ""}
                          onChange={(e) =>
                            setDraft({
                              ...draft,
                              chapter_id: e.target.value || null,
                            })
                          }
                        >
                          <option value="">未归属</option>
                          {items
                            .filter((x) => !x.deleted && x.kind === "chapter")
                            .map((x) => (
                              <option key={x.id} value={x.id}>
                                {x.title}
                              </option>
                            ))}
                        </select>
                      </label>
                    )}
                    <AssetProperties
                      key={draft.id}
                      entity={draft}
                      items={items}
                      onChange={(attributes) => {
                        setDraft({ ...draft, attributes });
                        setAttributesText(JSON.stringify(attributes, null, 2));
                      }}
                    />
                    <details className="advanced-properties">
                      <summary>高级自定义属性</summary>
                      <p className="muted">
                        可按需扩充字段；此处与上方表单编辑同一份属性。
                      </p>
                      <textarea
                        aria-label="自定义属性 JSON"
                        className="code-input"
                        value={attributesText}
                        onChange={(e) => setAttributesText(e.target.value)}
                        onBlur={() => {
                          try {
                            const value = JSON.parse(attributesText);
                            if (
                              !value ||
                              Array.isArray(value) ||
                              typeof value !== "object"
                            )
                              throw new Error();
                            setDraft({ ...draft, attributes: value });
                          } catch {
                            setError(
                              "属性必须是合法的 JSON 对象，请修正后再保存。",
                            );
                          }
                        }}
                      />
                    </details>
                  </div>
                </details>
              )}
              {tab === "history" && (
                <div className="history-panel">
                  <div className="history-list">
                    {history.map((h) => (
                      <button
                        key={h.revision}
                        className={
                          oldRevision?.revision === h.revision ? "active" : ""
                        }
                        onClick={() => setOldRevision(h)}
                      >
                        <strong>r{h.revision}</strong>
                        <span>{new Date(h.updated_at).toLocaleString()}</span>
                        <small>{h.title}</small>
                      </button>
                    ))}
                  </div>
                  <div className="revision-preview">
                    {oldRevision ? (
                      <>
                        <h3>
                          {oldRevision.title}{" "}
                          <small>r{oldRevision.revision}</small>
                        </h3>
                        <div className="diff-text">
                          {diffChars(oldRevision.body, draft.body).map(
                            (p, i) => (
                              <span
                                key={i}
                                className={
                                  p.added ? "added" : p.removed ? "removed" : ""
                                }
                              >
                                {p.value}
                              </span>
                            ),
                          )}
                        </div>
                        <button
                          className="secondary"
                          disabled={
                            oldRevision.revision === draft.revision || busy
                          }
                          onClick={() =>
                            action(async () => {
                              await mutate("restore", {
                                expected_revision: draft.revision,
                                revision: oldRevision.revision,
                              });
                              setNotice("已创建恢复版本，后续历史未被抹除");
                            })
                          }
                        >
                          <RotateCcw size={14} />
                          将此历史恢复为新版本
                        </button>
                      </>
                    ) : (
                      <p className="muted">选择一个历史版本，对比当前文字。</p>
                    )}
                  </div>
                </div>
              )}
            </div>
            <footer className="document-footer">
              <span>
                {Array.from(draft.body).length.toLocaleString()} 字符
                {selection ? ` · 已选 ${selection[1] - selection[0]} 字符` : ""}
              </span>
              <div>
                <button
                  title="上移"
                  onClick={() => moveBy(-1)}
                  disabled={busy || dirty}
                >
                  <ArrowUp size={14} />
                </button>
                <button
                  title="下移"
                  onClick={() => moveBy(1)}
                  disabled={busy || dirty}
                >
                  <ArrowDown size={14} />
                </button>
                <button
                  onClick={() => showDialog("move")}
                  disabled={busy || dirty}
                >
                  移动到
                </button>
                <button
                  onClick={() => showDialog("split")}
                  disabled={busy || dirty}
                >
                  <Scissors size={13} />
                  拆分
                </button>
                <button
                  onClick={() => showDialog("merge")}
                  disabled={busy || dirty}
                >
                  <Merge size={13} />
                  合并
                </button>
                {draft.kind === "manuscript" && !draft.finalized && (
                  <button
                    onClick={() =>
                      action(async () => {
                        await mutate("finalize", {
                          expected_revision: draft.revision,
                        });
                        setNotice("已定稿，现在可以生成章后状态提案");
                      })
                    }
                    disabled={busy || dirty}
                  >
                    确认定稿
                  </button>
                )}
                {draft.deleted && (
                  <button
                    onClick={() =>
                      action(async () => {
                        const value = await api<{
                          entities: Entity[];
                          operation_id: string;
                        }>(prefix + "/entities/" + draft.id, "PUT", {
                          ...input(draft),
                          deleted: false,
                          expected_revision: draft.revision,
                        });
                        await adopt(value);
                        setTrash(false);
                      })
                    }
                  >
                    恢复条目
                  </button>
                )}
              </div>
            </footer>
          </>
        )}
      </main>
      {draft &&
        discussEntry?.id === draft.id &&
        discussEntry.revision === draft.revision &&
        (!discussEntry.proposalId ||
          discussEntry.proposalId === pending?.id) && (
          <RevisionDialog
            projectId={pid}
            target={{
              kind: "saved",
              entity_id: draft.id,
              revision: draft.revision,
            }}
            content={
              discussEntry.proposalId
                ? {
                    title: proposalTitle,
                    body: proposalBody,
                    modules: proposalModules,
                  }
                : {
                    title: draft.title,
                    body: editorModules ? editorExtra : draft.body,
                    modules: editorModules,
                    chapter_count:
                      draft.kind === "arc" &&
                      typeof draft.attributes?.planned_chapters === "number"
                        ? draft.attributes.planned_chapters
                        : null,
                  }
            }
            fields={discussEntry.proposalId ? proposalFields : editorFields}
            provider={provider}
            model={model}
            mode="discuss"
            applyLabel={
              discussEntry.proposalId ? "应用到待审提案" : "载入编辑器"
            }
            onApply={applyDiscussedRevision}
            onClose={() => setDiscussEntry(null)}
            onCollaborate={(start) => {
              setDiscussEntry(null);
              setCollaboration(start);
            }}
          />
        )}
      {pid && collaboration && (
        <CollaborationDialog
          projectId={pid}
          projectTitle={project?.title}
          provider={provider}
          items={items}
          start={collaboration}
          canApply={() => {
            if (!dirty) return true;
            window.alert("请先保存当前编辑内容，再应用联动修改。");
            return false;
          }}
          onApply={async (result) => {
            await adopt({
              entities: result.entities ?? [],
              operation_id: result.plan.operation_id ?? undefined,
            });
            setNotice("已应用所选联动修改");
          }}
          onVisit={(id) => {
            const entry = items.find((row) => row.id === id && !row.deleted);
            if (entry && choose(entry)) setCollaboration(null);
          }}
          onClose={() => setCollaboration(null)}
        />
      )}
      {pid && consistencyOpen && (
        <ConsistencyDialog
          projectId={pid}
          items={items}
          activeId={draft?.deleted ? undefined : draft?.id}
          view={consistency}
          onUpdate={setConsistency}
          onDiscuss={(start) => {
            setConsistencyOpen(false);
            setCollaboration(start);
          }}
          onVisit={(id) => {
            const entry = items.find((row) => row.id === id && !row.deleted);
            if (entry && choose(entry)) setConsistencyOpen(false);
          }}
          onClose={() => setConsistencyOpen(false)}
        />
      )}
      {right && !centerAI && (
        <aside className="assistant">
          <div className="assistant-title">
            <span className="assistant-spark">
              <Sparkles size={19} />
            </span>
            <div>
              <strong>创作助手</strong>
              <small>
                {provider === "mock"
                  ? "模拟模式 · 无需 API"
                  : "真实模型 · 将发送上下文"}
              </small>
            </div>
            <span className="assistant-badge">
              {provider === "mock" ? "MOCK" : "API"}
            </span>
          </div>
          <div className="assistant-tabs">
            {(["task", "context", "proposal", "runs"] as const).map((t) => (
              <button
                key={t}
                className={rightTab === t ? "active" : ""}
                onClick={() => setRightTab(t)}
              >
                {
                  {
                    task: "任务",
                    context: "上下文",
                    proposal: "提案",
                    runs: "记录",
                  }[t]
                }
              </button>
            ))}
          </div>
          <div className="assistant-body">
            {rightTab === "task" && (
              <>
                <div className="assistant-note">
                  <ShieldCheck size={16} />
                  <span>
                    每次生成一份提案，你可以编辑后再决定是否采用。
                    <br />
                    生成期间不会修改正式内容。
                  </span>
                </div>
                <label>
                  创作任务
                  <select
                    aria-label="创作任务"
                    value={task}
                    onChange={(e) =>
                      draft &&
                      setTaskChoice({
                        target: draft.id,
                        task: e.target.value as TaskInput["task"],
                      })
                    }
                  >
                    {allowedTasks.map((v) => (
                      <option key={v} value={v}>
                        {ses?.tasks[v] ?? v}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="target-card">
                  <span className="eyebrow">当前目标</span>
                  <strong>{draft?.title || "请先选择一个条目"}</strong>
                  <span>
                    {draft ? "基于 r" + draft.revision : "从左侧目录选择"}
                  </span>
                </div>
                <label>
                  你的要求
                  <textarea
                    aria-label="创作要求"
                    rows={5}
                    placeholder="这一次，你想让故事往哪里走？"
                    value={instruction}
                    onChange={(e) => setInstruction(e.target.value)}
                  />
                </label>
                <div className="form-row">
                  <label>
                    模型来源
                    <select
                      aria-label="模型来源"
                      value={provider}
                      onChange={(e) =>
                        setProvider(e.target.value as "mock" | "compatible")
                      }
                    >
                      <option value="mock">Mock 模拟模型</option>
                      <option value="compatible">兼容 API</option>
                    </select>
                  </label>
                  {provider === "compatible" ? (
                    <label>
                      模型名
                      <input
                        value={model}
                        placeholder="由启动环境配置"
                        onChange={(e) => setModel(e.target.value)}
                      />
                    </label>
                  ) : (
                    <label>
                      模拟情形
                      <select
                        value={mockMode}
                        onChange={(e) =>
                          setMockMode(e.target.value as TaskInput["mock_mode"])
                        }
                      >
                        <option value="normal">正常</option>
                        <option value="slow">缓慢输出</option>
                        <option value="invalid">结构错误</option>
                        <option value="error">请求失败</option>
                      </select>
                    </label>
                  )}
                </div>
                {provider === "compatible" && (
                  <div>
                    <p className="muted">
                      {ses?.provider.configured
                        ? ses.provider.base_url
                        : "请先配置兼容模型 API。"}
                    </p>
                    <button
                      className="secondary full"
                      onClick={() => setModal("settings")}
                    >
                      配置模型 API
                    </button>
                  </div>
                )}
                <details className="prompt-box" open={promptEditing}>
                  <summary
                    onClick={(e) => {
                      e.preventDefault();
                      setPromptEditing(!promptEditing);
                    }}
                  >
                    任务 Prompt <span>r{promptRev}</span>
                  </summary>
                  <textarea
                    aria-label="任务 Prompt"
                    rows={7}
                    value={prompt}
                    onChange={(e) => setPrompt(e.target.value)}
                  />
                  <div className="button-row">
                    <button
                      onClick={() =>
                        action(async () => {
                          const p = await api<{
                            revision: number;
                            content: string;
                            versions: typeof promptHistory;
                          }>(prefix + "/prompts/" + task, "POST", {
                            content: prompt,
                          });
                          setPromptRev(p.revision);
                          setPromptHistory(p.versions);
                          setNotice("Prompt 已保存为新版本");
                        })
                      }
                    >
                      保存新版本
                    </button>
                    <button onClick={() => setPrompt(promptDefault)}>
                      恢复默认到编辑区
                    </button>
                  </div>
                  {promptHistory.length > 0 && (
                    <select
                      aria-label="Prompt 历史"
                      defaultValue=""
                      onChange={(e) => {
                        const p = promptHistory.find(
                          (x) => x.revision === Number(e.target.value),
                        );
                        if (p) setPrompt(p.content);
                      }}
                    >
                      <option value="">查看历史 Prompt</option>
                      {promptHistory.map((p) => (
                        <option key={p.revision} value={p.revision}>
                          r{p.revision}
                        </option>
                      ))}
                    </select>
                  )}
                </details>
                <div className="form-row">
                  <label>
                    上下文总预算（token）
                    <input
                      type="number"
                      min={256}
                      max={100000}
                      value={budget}
                      onChange={(e) => setBudget(Number(e.target.value))}
                    />
                  </label>
                  <label>
                    输出上限（token）
                    <input
                      type="number"
                      min={256}
                      max={16000}
                      step={1}
                      value={outputLimit}
                      onChange={(e) => setOutputLimit(Number(e.target.value))}
                    />
                  </label>
                </div>
                <button
                  className="secondary full"
                  disabled={!draft || busy}
                  onClick={() =>
                    action(async () => {
                      setContext(
                        await api<Context>(
                          prefix + "/context",
                          "POST",
                          request(),
                        ),
                      );
                      setRightTab("context");
                    })
                  }
                >
                  预览实际上下文
                </button>
                <button
                  className="primary full"
                  disabled={
                    !draft || busy || (!!run && ACTIVE.includes(run.status))
                  }
                  onClick={start}
                >
                  <Sparkles size={15} />
                  生成候选
                </button>
                <button
                  type="button"
                  className="secondary full"
                  disabled={!draft || draft.deleted || busy}
                  onClick={() =>
                    draft &&
                    setDiscussEntry({ id: draft.id, revision: draft.revision })
                  }
                >
                  先讨论方案
                </button>
                <p className="helper">
                  {task === "polish"
                    ? "先在正文编辑器选中文字，再生成精修候选。"
                    : task === "extract"
                      ? "先确认正文定稿。提取结果需作者核实，接受后下一章才能读取。"
                      : "任务使用已保存内容。你可以随时绕过助手，直接编辑。"}
                </p>
              </>
            )}
            {rightTab === "context" &&
              (context ? (
                <>
                  <div className="context-stats">
                    <strong>
                      ≈ {context.estimated_input_tokens.toLocaleString()}
                    </strong>
                    <span>
                      输入 token · {context.estimate_method}
                      <br />
                      输出预留 {context.reserved_output_tokens}
                    </span>
                  </div>
                  {context.refs.map((r) => (
                    <button
                      key={r.id}
                      className="reference"
                      onClick={() => {
                        const entity = items.find((x) => x.id === r.id);
                        if (entity) choose(entity);
                      }}
                    >
                      <span>
                        {r.required ? "必须项" : "选入资料"} · {r.label}
                      </span>
                      <strong>{r.title}</strong>
                      <small>
                        r{r.revision} <ChevronRight size={12} />
                      </small>
                    </button>
                  ))}
                  {context.omitted.map((r, i) => (
                    <p key={i} className="muted">
                      已省略：{r.title} · {r.reason}
                    </p>
                  ))}
                  <details className="raw-context">
                    <summary>实际发送消息</summary>
                    <pre>{JSON.stringify(context.messages, null, 2)}</pre>
                  </details>
                </>
              ) : (
                <div className="panel-empty">
                  <Layers size={30} />
                  <h3>让每一份资料都有来处</h3>
                  <p>在任务页预览上下文，查看实际送入模型的资料与版本。</p>
                </div>
              ))}
            {rightTab === "proposal" &&
              (run ? (
                <>
                  <div className="run-status">
                    <span
                      className={ACTIVE.includes(run.status) ? "pulse" : ""}
                    />
                    {STATUS[run.status] || run.status}
                  </div>
                  {ACTIVE.includes(run.status) && (
                    <button
                      className="secondary full"
                      onClick={() =>
                        action(async () => {
                          setRun(
                            await api<Run>(
                              prefix + "/runs/" + run.id + "/cancel",
                              "POST",
                            ),
                          );
                        })
                      }
                    >
                      取消生成 · 保留已输出内容
                    </button>
                  )}
                  {run.error && <p className="danger-text">{run.error}</p>}
                  {pending ? (
                    <>
                      <div className="proposal-info">
                        基于目标 r{pending.payload.base_revision} · 仅此条目
                        {pending.payload.selection ? "的选区" : ""}
                        <br />
                        采用前可自由修改候选，其他条目不会被覆盖。
                        {run.request.provider === "mock" && (
                          <>
                            <br />
                            此提案由模拟模型生成，用于测试。
                          </>
                        )}
                      </div>
                      <section
                        className="proposal-markdown"
                        aria-label="提案预览"
                      >
                        <h3>{proposalTitle}</h3>
                        <MarkdownContent text={editedProposalMarkdown} />
                      </section>
                      <details className="diff-box" key={pending.id}>
                        <summary>编辑提案</summary>
                        <label>
                          候选标题
                          <input
                            aria-label="候选标题"
                            value={proposalTitle}
                            onChange={(e) => setProposalTitle(e.target.value)}
                          />
                        </label>
                        {proposalModules && proposalFields && (
                          <WritingFields
                            fields={proposalFields}
                            values={proposalModules}
                            onChange={(key, value) =>
                              setProposalModules({
                                ...proposalModules,
                                [key]: value,
                              })
                            }
                          />
                        )}
                        <label>
                          {proposalModules ? "补充内容" : "候选内容"}
                          <textarea
                            className="candidate-text"
                            rows={proposalModules ? 4 : 12}
                            aria-label={
                              proposalModules ? "提案补充内容" : "候选内容"
                            }
                            value={proposalBody}
                            onChange={(e) => setProposalBody(e.target.value)}
                          />
                        </label>
                      </details>
                      <details className="diff-box">
                        <summary>原文与候选差异</summary>
                        <div className="diff-text">
                          {diffChars(
                            pending.payload.selection
                              ? Array.from(
                                  items.find(
                                    (x) => x.id === pending.payload.target_id,
                                  )?.body || "",
                                )
                                  .slice(...pending.payload.selection)
                                  .join("")
                              : items.find(
                                  (x) => x.id === pending.payload.target_id,
                                )?.body || "",
                            editedProposalMarkdown,
                          ).map((p, i) => (
                            <span
                              key={i}
                              className={
                                p.added ? "added" : p.removed ? "removed" : ""
                              }
                            >
                              {p.value}
                            </span>
                          ))}
                        </div>
                      </details>
                      <div className="button-row">
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() => decide(pending, true)}
                        >
                          <Check size={14} />
                          接受提案
                        </button>
                        <button
                          type="button"
                          className="secondary"
                          disabled={
                            busy ||
                            draft?.id !== pending.payload.target_id ||
                            draft?.revision !== pending.payload.base_revision
                          }
                          onClick={() =>
                            draft &&
                            setDiscussEntry({
                              id: draft.id,
                              revision: draft.revision,
                              proposalId: pending.id,
                            })
                          }
                        >
                          先讨论方案
                        </button>
                        <button
                          className="secondary"
                          disabled={busy}
                          onClick={() => decide(pending, false)}
                        >
                          <X size={14} />
                          拒绝
                        </button>
                      </div>
                    </>
                  ) : (
                    <>
                      {outputPreview && (
                        <section
                          className="proposal-markdown"
                          aria-label={
                            run.request.task === "review"
                              ? "审校报告"
                              : "模型提案"
                          }
                        >
                          <h3>{outputPreview.title}</h3>
                          <MarkdownContent
                            text={proposalMarkdown(
                              outputPreview,
                              proposalFields,
                            )}
                          />
                          {run.recovery_blocked && (
                            <p className="muted">{run.recovery_blocked}</p>
                          )}
                        </section>
                      )}
                      {run.recoverable && (
                        <button
                          className="primary full"
                          disabled={busy}
                          onClick={() =>
                            action(async () => {
                              const updated = await api<Run>(
                                prefix + "/runs/" + run.id + "/recovery",
                                "POST",
                              );
                              setRun(updated);
                              setRuns((list) =>
                                list.map((item) =>
                                  item.id === updated.id
                                    ? { ...item, status: updated.status }
                                    : item,
                                ),
                              );
                            })
                          }
                        >
                          恢复一份提案
                        </button>
                      )}
                      {run.output.trim() ? (
                        outputPreview ||
                        looksLikeStructuredOutput(run.output) ? (
                          <details className="diff-box">
                            <summary>查看模型原始输出</summary>
                            <pre className="run-output">{run.output}</pre>
                          </details>
                        ) : (
                          <MarkdownContent
                            text={run.output}
                            className="proposal-markdown"
                          />
                        )
                      ) : (
                        <p className="muted">
                          {ACTIVE.includes(run.status)
                            ? "正在等待模型返回内容…"
                            : "本次没有收到正文。"}
                        </p>
                      )}
                      {!ACTIVE.includes(run.status) && (
                        <button
                          className="secondary full"
                          onClick={() => {
                            const target = items.find(
                              (x) =>
                                x.id === run.request.target_id && !x.deleted,
                            );
                            if (!target) {
                              setError(
                                "原任务目标已删除，请先恢复或选择新条目。",
                              );
                              return;
                            }
                            if (!guard()) return;
                            setSelected(target.id);
                            setTaskChoice({
                              target: target.id,
                              task: run.request.task,
                            });
                            setInstruction(run.request.instruction || "");
                            setProvider(run.request.provider || "mock");
                            setModel(run.request.model || "");
                            setBudget(run.request.max_context_tokens ?? 12000);
                            setOutputLimit(
                              run.request.max_output_tokens ?? 4096,
                            );
                            setSelection(null);
                            setRightTab("task");
                          }}
                        >
                          回到任务页重试
                        </button>
                      )}
                    </>
                  )}
                  {run.usage && (
                    <p className="usage">
                      {run.usage.estimated
                        ? "用量为保守估算"
                        : "供应商返回用量"}{" "}
                      · 费用未知
                      <br />
                      {JSON.stringify(run.usage)}
                    </p>
                  )}
                </>
              ) : (
                <div className="panel-empty">
                  <Sparkles size={31} />
                  <h3>灵感先成为候选</h3>
                  <p>选择任务并生成后，在这里比较、编辑、接受或拒绝。</p>
                  <div className="proposal-steps">
                    <span>生成</span>
                    <ChevronRight size={12} />
                    <span>比较</span>
                    <ChevronRight size={12} />
                    <span>你来决定</span>
                  </div>
                </div>
              ))}
            {rightTab === "runs" && (
              <>
                <div className="section-caption">
                  任务记录{" "}
                  <button
                    className="text-btn"
                    onClick={() =>
                      api<typeof runs>(prefix + "/runs")
                        .then(setRuns)
                        .catch(fail)
                    }
                  >
                    刷新
                  </button>
                </div>
                {runs.length ? (
                  runs.map((r) => (
                    <button
                      key={r.id}
                      className="run-card"
                      onClick={() =>
                        action(async () => {
                          setRun(await api<Run>(prefix + "/runs/" + r.id));
                          setRightTab("proposal");
                        })
                      }
                    >
                      <strong>{STATUS[r.status] || r.status}</strong>
                      <span>{new Date(r.created_at).toLocaleString()}</span>
                      <small>{r.id.slice(0, 8)}</small>
                    </button>
                  ))
                ) : (
                  <p className="muted">
                    还没有任务。每次尝试的输入、输出与结果都会保留在本机。
                  </p>
                )}
              </>
            )}
          </div>
          <div className="assistant-bottom">
            <CircleHelp size={13} />
            AI 可能出错，创作由你掌舵
          </div>
        </aside>
      )}
      {modal && (
        <div
          className="modal-backdrop"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setModal(null);
          }}
        >
          <section
            className={
              modal === "project-folders"
                ? "modal project-folders-modal"
                : "modal"
            }
            role="dialog"
            aria-modal="true"
            aria-labelledby="workspace-dialog-title"
          >
            <button
              className="modal-close icon-btn"
              aria-label="关闭对话框"
              onClick={() => setModal(null)}
            >
              <X size={19} />
            </button>
            <span className="eyebrow">MOJIAN WORKSPACE</span>
            <h2 id="workspace-dialog-title">
              {{
                project: "开启一本新书",
                create: "添加创作条目",
                split: "拆分当前条目",
                merge: "合并创作条目",
                move: "移动到新的位置",
                settings: "项目与本机设置",
                debug: "调试模式",
                "project-folders": "管理项目文件夹",
                operations: "操作记录",
                "rename-project": "修改项目名称",
              }[modal] || "项目设置"}
            </h2>
            {modal === "project-folders" && (
              <ProjectFolders
                currentId={pid}
                canDelete={(id) => id !== pid || !dirty}
                onOpen={async (entry) => {
                  if (entry.id !== pid && !guard()) return;
                  if (entry.archived) {
                    await api("/projects/" + entry.id, "PATCH", {
                      archived: false,
                    });
                    await loadProjects();
                  }
                  setPid(entry.id);
                  setModal(null);
                }}
                onFoldersChanged={async (removedId) => {
                  if (removedId && removedId === pid) setPid("");
                  await loadProjects();
                }}
              />
            )}
            {["project", "create", "split", "rename-project"].includes(
              modal,
            ) && (
              <label>
                {modal === "project"
                  ? "小说项目名"
                  : modal === "split"
                    ? "新条目标题"
                    : "标题"}
                <input
                  autoFocus
                  aria-label="新建标题"
                  value={modalText}
                  onChange={(e) => setModalText(e.target.value)}
                  onKeyDown={(e) =>
                    e.key === "Enter" && modalText.trim() && doDialog()
                  }
                  placeholder="给它一个名字，也可以之后修改"
                />
              </label>
            )}
            {modal === "create" && (
              <>
                <label>
                  条目类型
                  <select
                    aria-label="新建类型"
                    value={modalKind}
                    onChange={(e) => {
                      setModalKind(e.target.value as Kind);
                      setModalTarget("");
                    }}
                  >
                    {Object.entries(LABEL).map(([v, l]) => (
                      <option key={v} value={v}>
                        {l}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  {modalKind === "manuscript" ? "关联章节" : "放在条目下"}
                  <select
                    value={modalTarget}
                    onChange={(e) => setModalTarget(e.target.value)}
                  >
                    <option value="">
                      {modalKind === "manuscript" && draft?.kind === "chapter"
                        ? draft.title
                        : "根目录 / 未归属"}
                    </option>
                    {items
                      .filter(
                        (x) =>
                          !x.deleted &&
                          (modalKind === "manuscript"
                            ? x.kind === "chapter"
                            : TREE.includes(modalKind)
                              ? TREE.includes(x.kind) &&
                                TREE.indexOf(x.kind) < TREE.indexOf(modalKind)
                              : x.kind === modalKind),
                      )
                      .map((x) => (
                        <option key={x.id} value={x.id}>
                          {x.title}
                        </option>
                      ))}
                  </select>
                </label>
              </>
            )}
            {modal === "split" && (
              <p className="muted">
                将从
                {selection
                  ? `选区起点（第 ${selection[0]} 个字符）`
                  : "文本中点"}
                拆分。正文拆分将同时新建后半部章节；原始版本仍可查看，整组操作可以撤销。
              </p>
            )}
            {(modal === "merge" || modal === "move") && (
              <label>
                {modal === "merge" ? "合并到当前条目末尾" : "新父条目"}
                <select
                  aria-label="目标条目"
                  value={modalTarget}
                  onChange={(e) => setModalTarget(e.target.value)}
                >
                  <option value="">
                    {modal === "move" ? "根目录" : "请选择条目"}
                  </option>
                  {items
                    .filter(
                      (x) =>
                        !x.deleted &&
                        x.id !== selected &&
                        (modal === "merge"
                          ? x.kind === draft?.kind
                          : draft && TREE.includes(draft.kind)
                            ? TREE.includes(x.kind) &&
                              TREE.indexOf(x.kind) < TREE.indexOf(draft.kind)
                            : x.kind === draft?.kind),
                    )
                    .map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.title}
                      </option>
                    ))}
                </select>
              </label>
            )}
            {modal === "merge" && (
              <p className="muted">
                当前条目保留
                ID，另一条目进入回收站。正文按当前→选中顺序合并；子节点及章节关联将重新指向当前条目，自定义属性保留在
                merged_sources 中。
              </p>
            )}
            {[
              "project",
              "create",
              "split",
              "merge",
              "move",
              "rename-project",
            ].includes(modal) && (
              <div className="modal-actions">
                <button className="secondary" onClick={() => setModal(null)}>
                  取消
                </button>
                <button
                  className="primary"
                  disabled={
                    busy ||
                    (["project", "create", "split", "rename-project"].includes(
                      modal,
                    ) &&
                      !modalText.trim())
                  }
                  onClick={doDialog}
                >
                  确认{modal === "project" ? "创建" : ""}
                </button>
              </div>
            )}
            {modal === "debug" && <DebugPanel initial={ses?.debug} />}
            {modal === "settings" && (
              <>
                <button className="secondary" onClick={() => setModal("debug")}>
                  调试模式与错误记录
                </button>
                <h3>模型 API</h3>
                <ProviderSettings
                  config={ses?.provider}
                  onChange={(config) => {
                    setSes((value) =>
                      value ? { ...value, provider: config } : value,
                    );
                    setModel(config.model);
                    setContext(null);
                  }}
                />
                <div className="settings-group">
                  <h3>{project?.title || "尚未选择项目"}</h3>
                  <p className="muted">
                    本地数据位于项目目录的 data 文件夹。API Key
                    不进入项目或导出文件。
                  </p>
                  <div className="button-row">
                    <button onClick={() => setModal("project-folders")}>
                      管理项目文件夹
                    </button>
                    <button
                      disabled={!pid}
                      onClick={() => showDialog("rename-project")}
                    >
                      修改项目名
                    </button>
                    <button
                      disabled={!pid}
                      onClick={() =>
                        action(async () => {
                          await api(prefix, "PATCH", { archived: true });
                          await loadProjects();
                          setPid("");
                          setItems([]);
                          setSelected("");
                          setDraft(null);
                          setModal(null);
                        })
                      }
                    >
                      归档项目
                    </button>
                  </div>
                </div>
                <h3>导出与恢复</h3>
                <div className="export-grid">
                  {[
                    ["backup", "完整备份 .zip"],
                    ["md", "阅读稿 Markdown"],
                    ["txt", "阅读稿 TXT"],
                    ["json", "当前对象 JSON"],
                  ].map(([f, l]) => (
                    <button disabled={!pid} key={f} onClick={() => download(f)}>
                      <Download size={15} />
                      {l}
                    </button>
                  ))}
                </div>
                <button
                  className="secondary full"
                  onClick={() => restoreFile.current?.click()}
                >
                  从完整备份恢复为新项目
                </button>
                <p className="muted">
                  完整备份保留修订、关系、提案与 Prompt；Markdown/JSON
                  导出不包含完整历史。恢复不会覆盖现有项目。
                </p>
                <h3>导入与索引</h3>
                <button
                  disabled={!pid}
                  className="secondary full"
                  onClick={() => importFile.current?.click()}
                >
                  导入 TXT / Markdown 为草案资料
                </button>
                <button
                  disabled={!pid}
                  className="text-btn"
                  onClick={() =>
                    action(async () => {
                      const value = await api<{ indexed: number }>(
                        prefix + "/reindex",
                        "POST",
                      );
                      setNotice(`已重建 ${value.indexed} 条关键词索引`);
                      setModal(null);
                    })
                  }
                >
                  重建关键词索引
                </button>
                {projects
                  .filter((p) => p.archived)
                  .map((p) => (
                    <button
                      key={p.id}
                      className="text-btn"
                      onClick={() =>
                        action(async () => {
                          await api("/projects/" + p.id, "PATCH", {
                            archived: false,
                          });
                          await loadProjects();
                          setPid(p.id);
                          setModal(null);
                        })
                      }
                    >
                      恢复归档：{p.title}
                    </button>
                  ))}
              </>
            )}
            {modal === "conflict" && conflict && (
              <>
                <h3>
                  内容已改变 · r{conflict.base.revision} → r
                  {conflict.server.revision}
                </h3>
                <p className="muted">
                  保存已停止，没有覆盖任何一方。比较后可保留你的文字，基于最新版本继续手动整理，再单独点击保存。
                </p>
                <div className="conflict-columns">
                  <div>
                    <strong>原始版本</strong>
                    <pre>{conflict.base.body}</pre>
                  </div>
                  <div>
                    <strong>项目当前版本</strong>
                    <pre>
                      {conflict.server.title + "\n\n" + conflict.server.body}
                    </pre>
                  </div>
                  <div>
                    <strong>你的本地草稿</strong>
                    <pre>
                      {conflict.local.title + "\n\n" + conflict.local.body}
                    </pre>
                  </div>
                </div>
                <button
                  className="primary"
                  onClick={() => {
                    setItems((list) =>
                      list.map((x) =>
                        x.id === conflict.server.id ? conflict.server : x,
                      ),
                    );
                    setDraft({
                      ...conflict.local,
                      revision: conflict.server.revision,
                    });
                    setAttributesText(
                      JSON.stringify(conflict.local.attributes || {}, null, 2),
                    );
                    setModal(null);
                    setError("");
                    setNotice(
                      "已保留你的草稿。请合并需要的内容后再保存；尚未覆盖项目当前版本。",
                    );
                  }}
                >
                  保留我的草稿，基于最新版本继续编辑
                </button>
                <button
                  className="secondary"
                  onClick={() => {
                    setItems((list) =>
                      list.map((x) =>
                        x.id === conflict.server.id ? conflict.server : x,
                      ),
                    );
                    setDraft(conflict.server);
                    setAttributesText(
                      JSON.stringify(conflict.server.attributes || {}, null, 2),
                    );
                    localStorage.removeItem(
                      "novel:draft:" + pid + ":" + conflict.server.id,
                    );
                    setModal(null);
                    setError("");
                  }}
                >
                  载入项目版本，放弃本地修改
                </button>
              </>
            )}
            {modal === "operations" && (
              <div className="operation-list">
                {operations.map((op) => (
                  <div key={op.id}>
                    <span>
                      {op.kind === "detach_purged_entity"
                        ? "清理已删除条目的关联"
                        : op.kind === "collaboration"
                          ? "AI 联动修改"
                          : op.kind}
                      <small>{new Date(op.created_at).toLocaleString()}</small>
                    </span>
                    <button
                      disabled={
                        !!op.undone_by ||
                        busy ||
                        op.kind === "detach_purged_entity"
                      }
                      onClick={() =>
                        action(async () => {
                          if (!guard()) return;
                          const result = await api<{
                            entities: Entity[];
                            operation_id: string;
                          }>(prefix + "/operations/" + op.id + "/undo", "POST");
                          await adopt(result);
                          setOperations(await api(prefix + "/operations"));
                          setNotice("操作已撤销为新版本");
                        })
                      }
                    >
                      {op.kind === "detach_purged_entity"
                        ? "不可撤销"
                        : op.undone_by
                          ? "已撤销"
                          : "撤销整组"}
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      )}
      <input
        ref={restoreFile}
        type="file"
        hidden
        accept=".zip"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file)
            action(async () => {
              if (!guard()) return;
              const p = await restoreBackup(file);
              await loadProjects();
              setPid(p.id);
              setModal(null);
              setNotice("备份已恢复为独立新项目");
            });
          e.target.value = "";
        }}
      />
      <input
        ref={importFile}
        type="file"
        hidden
        accept=".txt,.md,.markdown"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file)
            action(async () => {
              if (file.size > 2_000_000)
                throw new Error("导入文件超过 2 MB 限制");
              if (!guard()) return;
              const text = await file.text();
              const value = await api<{
                entities: Entity[];
                operation_id: string;
              }>(prefix + "/entities", "POST", {
                kind: "world",
                title: file.name,
                body: text,
                status: "Draft",
                attributes: { imported: true },
              });
              await adopt(value, value.entities[0].id);
              setGroup("world");
              setModal(null);
              setNotice("已导入为可编辑草案，尚未进入正式知识库");
            });
          e.target.value = "";
        }}
      />
    </div>
  );
}
