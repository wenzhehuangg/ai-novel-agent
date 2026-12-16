import { createRoot } from "react-dom/client";
import App from "./App";
import { captureBrowserErrors, reportBrowserError } from "./debug";

captureBrowserErrors();
createRoot(document.getElementById("root")!, {
  onUncaughtError: (error) => reportBrowserError("react-render", error),
  onRecoverableError: (error) => reportBrowserError("react-recoverable", error),
}).render(<App />);
