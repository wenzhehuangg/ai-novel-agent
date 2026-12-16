import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { configureDebugReporting, type DebugSettings } from "./debug";

type DebugEvent = {
  time: string;
  source: "browser" | "backend" | "generation";
  message: string;
  status?: number;
  request_id?: string;
  run_id?: string;
  method?: string;
  route?: string;
  exceptions?: { type: string; frames: string[] }[];
  frames?: string[];
};

const SOURCES = { browser: "前端", backend: "后端", generation: "生成任务" };

export function DebugPanel({ initial }: { initial?: DebugSettings }) {
  const [settings, setSettings] = useState(initial);
  const [events, setEvents] = useState<DebugEvent[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const toggleRevision = useRef(0);

  useEffect(() => {
    let open = true;
    let loading = false;
    async function refresh() {
      if (loading || !open) return;
      loading = true;
      const revision = toggleRevision.current;
      try {
        const [config, result] = await Promise.all([
          api<DebugSettings>("/debug/settings"),
          api<{ events: DebugEvent[] }>("/debug/events"),
        ]);
        if (open) {
          if (toggleRevision.current === revision && revision % 2 === 0) {
            setSettings(config);
            configureDebugReporting(config.enabled);
          }
          setEvents(result.events);
          setError("");
        }
      } catch (err) {
        if (open)
          setError(err instanceof Error ? err.message : "读取调试记录失败");
      } finally {
        loading = false;
      }
    }
    void refresh();
    const interval = setInterval(refresh, 2000);
    return () => {
      open = false;
      clearInterval(interval);
    };
  }, []);

  async function toggle(enabled: boolean) {
    const previous = settings;
    toggleRevision.current++;
    setSettings((value) => value && { ...value, enabled });
    setSaving(true);
    try {
      const config = await api<DebugSettings>("/debug/settings", "PUT", {
        enabled,
      });
      setSettings(config);
      configureDebugReporting(config.enabled);
      setError("");
    } catch (err) {
      setSettings(previous);
      setError(err instanceof Error ? err.message : "修改调试设置失败");
    } finally {
      toggleRevision.current++;
      setSaving(false);
    }
  }

  return (
    <div className="debug-panel">
      <label className="core-check">
        <input
          type="checkbox"
          checked={settings?.enabled ?? false}
          disabled={!settings || saving}
          onChange={(event) => void toggle(event.target.checked)}
        />
        记录前端与后端报错
      </label>
      <p className="muted">
        {settings?.hot_reload
          ? "热更新已启用，保留当前浏览器标签页。"
          : "当前为普通服务。热更新可用 scripts/dev.ps1 启动。"}
      </p>
      {settings?.log_path && (
        <code className="debug-path">{settings.log_path}</code>
      )}
      {error && (
        <p className="danger-text" role="alert">
          {error}
        </p>
      )}
      <ul className="debug-events" aria-label="错误记录">
        {events.map((event, index) => (
          <li key={event.time + index}>
            <details>
              <summary>
                <time>{new Date(event.time).toLocaleTimeString()}</time>{" "}
                <span>{SOURCES[event.source]}</span> {event.message}
              </summary>
              <pre>
                {[
                  event.status &&
                    `${event.method} ${event.route} · HTTP ${event.status}`,
                  event.request_id && `请求编号 ${event.request_id}`,
                  event.run_id && `任务编号 ${event.run_id}`,
                  ...(event.frames || []),
                  ...(event.exceptions || []).flatMap((exception) => [
                    exception.type,
                    ...exception.frames,
                  ]),
                ]
                  .filter(Boolean)
                  .join("\n")}
              </pre>
            </details>
          </li>
        ))}
      </ul>
      {!events.length && <p className="muted">暂无调试记录。</p>}
    </div>
  );
}
