import { useEffect, useState } from "react";
import { api, type Project } from "./api";

type ProjectFolder = Project & { folder: string };
type FolderList = {
  root: string;
  projects: ProjectFolder[];
  trash: ProjectFolder[];
  warnings: string[];
};

const views = [
  ["active", "创作中"],
  ["archived", "已归档"],
  ["trash", "项目回收站"],
] as const;

export function ProjectFolders({
  currentId,
  canDelete,
  onOpen,
  onFoldersChanged,
}: {
  currentId: string;
  canDelete: (id: string) => boolean;
  onOpen: (project: ProjectFolder) => Promise<void>;
  onFoldersChanged: (removedId?: string) => Promise<void>;
}) {
  const [folders, setFolders] = useState<FolderList>();
  const [view, setView] = useState<(typeof views)[number][0]>("active");
  const [query, setQuery] = useState("");
  const [deleteTarget, setDeleteTarget] = useState<ProjectFolder>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function refresh() {
    setFolders(await api<FolderList>("/project-folders"));
  }

  async function act(run: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await run();
    } catch (err) {
      setError(err instanceof Error ? err.message : "无法完成文件夹操作");
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void act(refresh);
  }, []);

  function openFolder(project?: ProjectFolder) {
    void act(async () => {
      await api("/project-folders/open", "POST", {
        project_id: project?.id ?? null,
        trashed: !!project && view === "trash",
      });
    });
  }

  async function confirmDelete(target: ProjectFolder) {
    if (!canDelete(target.id)) {
      setError(
        "当前项目有未保存的修改。请先关闭项目文件夹管理，保存后再删除。",
      );
      return;
    }
    await act(async () => {
      await api("/project-folders/" + target.id, "DELETE");
      setDeleteTarget(undefined);
      setNotice(`「${target.title}」已移到项目回收站。`);
      await onFoldersChanged(target.id);
      await refresh();
    });
  }

  const entries =
    (view === "trash"
      ? folders?.trash
      : folders?.projects?.filter(
          (project) => project.archived === (view === "archived"),
        )) ?? [];
  const term = query.trim().toLocaleLowerCase();
  const visible = entries.filter(
    (project) =>
      project.title.toLocaleLowerCase().includes(term) ||
      project.id.includes(term),
  );

  return (
    <div className="project-folders">
      {folders && (
        <div className="folder-summary">
          <div>
            <strong>项目数据目录</strong>
            <code>{folders.root}</code>
          </div>
          <button
            className="secondary"
            disabled={busy}
            onClick={() => openFolder()}
          >
            浏览数据目录
          </button>
        </div>
      )}
      <div className="folder-filters">
        <div className="folder-tabs" aria-label="项目状态">
          {views.map(([value, label]) => (
            <button
              key={value}
              type="button"
              disabled={busy}
              aria-pressed={view === value}
              onClick={() => {
                setView(value);
                setDeleteTarget(undefined);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <input
          aria-label="搜索小说项目"
          placeholder="按项目名或编号搜索"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <button
          className="secondary"
          disabled={busy}
          onClick={() => void act(refresh)}
        >
          刷新
        </button>
      </div>
      {error && (
        <p className="danger-text" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="muted" role="status">
          {notice}
        </p>
      )}
      {!!folders?.warnings.length && (
        <p className="danger-text">{folders.warnings.join("；")}</p>
      )}
      {deleteTarget && (
        <div
          className="project-delete-confirm"
          role="group"
          aria-label="确认删除小说项目"
        >
          <strong>删除「{deleteTarget.title}」？</strong>
          <code>{deleteTarget.folder}</code>
          <p>整个小说项目文件夹会移到墨间的项目回收站，可从那里恢复。</p>
          <div className="button-row">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => setDeleteTarget(undefined)}
            >
              取消删除
            </button>
            <button
              className="danger-button"
              disabled={busy}
              onClick={() => void confirmDelete(deleteTarget)}
            >
              移到项目回收站
            </button>
          </div>
        </div>
      )}
      <ul className="folder-list" aria-label="小说项目文件夹">
        {visible.map((project) => (
          <li key={project.id}>
            <div className="folder-entry-text">
              <strong>{project.title}</strong>
              {project.id === currentId && view !== "trash" && (
                <span>当前项目</span>
              )}
              <code>{project.folder}</code>
            </div>
            <div className="button-row">
              <button
                className="secondary"
                disabled={busy}
                onClick={() => openFolder(project)}
              >
                浏览文件夹
              </button>
              {view === "trash" ? (
                <button
                  className="primary compact"
                  disabled={busy}
                  onClick={() =>
                    void act(async () => {
                      await api(
                        "/project-folders/" + project.id + "/restore",
                        "POST",
                      );
                      setNotice(`「${project.title}」已恢复。`);
                      await onFoldersChanged();
                      await refresh();
                    })
                  }
                >
                  恢复项目
                </button>
              ) : (
                <>
                  <button
                    className="primary compact"
                    disabled={busy}
                    onClick={() => void act(() => onOpen(project))}
                  >
                    {project.archived ? "取消归档并打开" : "打开项目"}
                  </button>
                  <button
                    className="danger-text"
                    disabled={busy}
                    onClick={() => setDeleteTarget(project)}
                  >
                    删除项目
                  </button>
                </>
              )}
            </div>
          </li>
        ))}
      </ul>
      {folders && !visible.length && (
        <p className="muted">
          {term
            ? "没有匹配的项目。"
            : view === "trash"
              ? "项目回收站是空的。"
              : "此列表没有项目。"}
        </p>
      )}
      {!folders && busy && <p className="muted">正在读取项目文件夹…</p>}
    </div>
  );
}
