type BrowserEvent = { kind: string; message: string; frames: string[] };

export type DebugSettings = {
  enabled: boolean;
  hot_reload: boolean;
  log_path: string;
};

let enabled = false;
let sessionToken = "";
const pending: BrowserEvent[] = [];
let timer: ReturnType<typeof setTimeout> | undefined;

export function configureDebugReporting(active: boolean, token = sessionToken) {
  enabled = active;
  sessionToken = token;
  if (!active) {
    pending.length = 0;
    clearTimeout(timer);
    timer = undefined;
  }
}

function scheduleFlush(delay = 0) {
  if (timer !== undefined) return;
  timer = setTimeout(async () => {
    const next = pending[0];
    try {
      if (!enabled || !next || !sessionToken) return;
      const response = await fetch("/api/debug/events", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Workbench-Token": sessionToken,
        },
        body: JSON.stringify(next),
      });
      if (response.ok && pending[0] === next) pending.shift();
    } catch {
      // Keep bounded reports in memory while the backend reloads.
    } finally {
      timer = undefined;
      if (enabled && pending.length > 0 && sessionToken) scheduleFlush(1000);
    }
  }, delay);
}

export function reportBrowserError(kind: string, cause: unknown) {
  if (!enabled) return;
  const error =
    cause instanceof Error
      ? cause
      : new Error(
          typeof cause === "string" ? cause : "浏览器抛出了非 Error 对象",
        );
  const frames = (error.stack || "")
    .split("\n")
    .slice(1, 9)
    .map((line) => line.replace(/[?&][^\s)]+/g, "").slice(0, 240));
  if (pending.length >= 50) return;
  pending.push({
    kind,
    message: `${error.name}: ${error.message}`.slice(0, 1000),
    frames,
  });
  scheduleFlush();
}

export function captureBrowserErrors() {
  const originalConsoleError = console.error.bind(console);
  console.error = (...args: unknown[]) => {
    originalConsoleError(...args);
    const error = args.find((arg): arg is Error => arg instanceof Error);
    if (error) reportBrowserError("console-error", error);
    else if (typeof args[0] === "string") reportBrowserError("console-error", args[0]);
  };
  window.addEventListener(
    "error",
    (event: Event) => {
      if (event instanceof ErrorEvent)
        reportBrowserError("window-error", event.error ?? event.message);
      else if (event.target instanceof HTMLElement)
        reportBrowserError(
          "resource-error",
          `资源加载失败（${event.target.tagName}）`,
        );
    },
    true,
  );
  window.addEventListener("unhandledrejection", (event) =>
    reportBrowserError("unhandled-rejection", event.reason),
  );
}
