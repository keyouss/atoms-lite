import { SandpackProvider, useSandpackClient, useSandpackConsole } from "@codesandbox/sandpack-react";
import { useEffect, useRef, useState } from "react";
import type { PreviewDiagnostic, PreviewOutcome } from "./generationApi";
import "./preview.css";

const starterFiles = {
  "/App.tsx": `import { useState } from "react";

export default function App() {
  const [count, setCount] = useState(0);
  return (
    <main>
      <h1>React starter</h1>
      <p>Use the counter to try the preview.</p>
      <output aria-live="polite">{count}</output>
      <button type="button" onClick={() => setCount(count + 1)}>Add one</button>
    </main>
  );
}`,
  "/styles.css": `
    body { margin: 0; color: #201c3b; background: #f6f3ff; font-family: system-ui, sans-serif; }
    main { max-width: 29rem; margin: 2.25rem auto; padding: 2rem; text-align: center; }
    h1 { margin: 0; font-size: clamp(1.4rem, 5vw, 2rem); }
    p { color: #50476a; }
    output { display: block; margin: 1.4rem 0 0.8rem; font-size: 2.4rem; font-variant-numeric: tabular-nums; }
    button { border: 0; border-radius: .55rem; padding: .65rem .9rem; color: white;
      background: #463ba2; font: inherit; cursor: pointer; }
    button:focus-visible { outline: 2px solid #463ba2; outline-offset: 3px; }
  `,
};

// This hosted origin pattern was verified with Sandpack Client 2.19.8 in the npm lockfile.
// A project keeps the same browser origin when its preview remounts or versions change.
function projectBundlerUrl(projectId: string): string | null {
  const label = projectId.replaceAll("-", "").toLowerCase();
  return /^[a-f0-9]{32}$/.test(label)
    ? `https://2-19-8-${label}-sandpack.codesandbox.io/`
    : null;
}

const statusLabels = {
  compiling: "Compiling",
  compiled: "Compiled",
  compile: "Compilation failed",
  runtime: "Runtime error",
  unavailable: "Preview unavailable",
} as const;

function boundedText(input: unknown, limit: number): string {
  return typeof input === "string"
    ? input.slice(0, limit).replaceAll("\0", "").replace(/[\uD800-\uDFFF]/gu, "�").trim() : "";
}

function logText(value: unknown): string {
  if (typeof value === "string") return boundedText(value, 1200);
  try { return boundedText(JSON.stringify(value), 1200); } catch { return "[unserializable]"; }
}

function PreviewFrame({ onOutcome }: { onOutcome?: (result: PreviewOutcome) => void }) {
  const { iframe, listen, sandpack, clientId } = useSandpackClient();
  const { logs, reset } = useSandpackConsole({ clientId, maxMessageCount: 60, showSyntaxError: true, resetOnPreviewRestart: true });
  const [status, setStatus] = useState<keyof typeof statusLabels>("compiling");
  const [diagnostic, setDiagnostic] = useState<PreviewDiagnostic | null>(null);
  const subscribe = useRef(listen);
  const reporter = useRef(onOutcome);
  useEffect(() => { reporter.current = onOutcome; }, [onOutcome]);

  useEffect(() => {
    let pendingError: PreviewDiagnostic | null = null;
    let compileFailed = false;
    let timer: number | undefined;
    let watchdog: number | undefined;

    function report(result: PreviewOutcome) {
      window.clearTimeout(watchdog);
      if (result.outcome === "error") {
        setDiagnostic(result.diagnostic);
        setStatus(result.diagnostic.kind);
      } else {
        setDiagnostic(null);
        setStatus("compiled");
      }
      reporter.current?.(result);
    }

    function reportError() {
      report({ outcome: "error", diagnostic: {
        kind: compileFailed ? "compile" : "runtime",
        message: pendingError?.message ?? "Sandpack reported a compilation error.",
        path: pendingError?.path ?? null,
      } });
    }

    function startCompile() {
      window.clearTimeout(timer);
      window.clearTimeout(watchdog);
      pendingError = null;
      compileFailed = false;
      setDiagnostic(null);
      setStatus("compiling");
      watchdog = window.setTimeout(() => report({ outcome: "error", diagnostic: {
        kind: "unavailable", message: "Sandpack did not complete the preview. Reload the preview to retry.", path: null,
      } }), 40_000);
    }

    startCompile();
    // The client hook returns a new listener wrapper on render while its client ID stays fixed.
    const stop = subscribe.current((message) => {
      if (message.type === "start") {
        startCompile();
      } else if (message.type === "action" && (message.action === "show-error"
        || (message.action === "notification" && message.notificationType === "error"))) {
        const detail = message.action === "show-error" ? boundedText(message.message || message.title, 3200) : boundedText(message.title, 3200);
        pendingError = {
          kind: "runtime", message: detail || "Sandpack reported a preview error.",
          path: message.action === "show-error" ? boundedText(message.path, 160) || null : null,
        };
        window.clearTimeout(timer);
        timer = window.setTimeout(reportError, 400);
      } else if (message.type === "done") {
        compileFailed = message.compilatonError;
        window.clearTimeout(timer);
        timer = window.setTimeout(() => {
          if (compileFailed || pendingError) reportError();
          else report({ outcome: "compiled" });
        }, compileFailed ? 400 : 800);
      }
    });
    return () => {
      stop();
      window.clearTimeout(timer);
      window.clearTimeout(watchdog);
    };
  }, []);

  const connectionError = sandpack.status === "timeout"
    ? "Could not connect to the Sandpack runtime. Reload the preview to retry."
    : null;

  return (
    <>
      <p className="preview-status" data-status={connectionError ? "unavailable" : status} role="status">
        {statusLabels[connectionError ? "unavailable" : status]}
      </p>
      <div className="preview-runtime">
        <iframe
          ref={iframe}
          title="Application preview"
          className="preview-frame"
          sandbox="allow-scripts allow-same-origin allow-forms allow-downloads"
          referrerPolicy="no-referrer"
        />
        {connectionError || diagnostic ? <p className="preview-error" role="alert">{connectionError ?? diagnostic?.message}</p>
          : status === "compiling" && <p className="preview-loading" role="status">Loading preview…</p>}
      </div>
      <details className="preview-console">
        <summary>Console ({logs.length})</summary>
        <button type="button" className="secondary-button" disabled={!logs.length} onClick={reset}>Clear console</button>
        {logs.length ? <ol aria-label="Preview console messages">
          {logs.map((log) => (
            <li key={log.id} data-level={log.method}>
              <strong>{log.method}</strong><code> {Array.isArray(log.data) && log.data.slice(0, 8).map(logText).join(" ").slice(0, 3200)}</code>
            </li>
          ))}
        </ol> : <p>No console messages.</p>}
      </details>
    </>
  );
}

export function ProjectPreview({
  projectId,
  versionId,
  files,
  isDraft = false,
  candidateId,
  onOutcome,
}: {
  projectId: string;
  versionId: string | null;
  files: Readonly<Record<string, string>>;
  isDraft?: boolean;
  candidateId?: string;
  onOutcome?: (result: PreviewOutcome) => void;
}) {
  const [reloadCount, setReloadCount] = useState(0);
  const bundlerURL = projectBundlerUrl(projectId);
  const isStarter = versionId === null && !isDraft && !candidateId;
  const previewFiles = isStarter ? starterFiles : files;

  if (!bundlerURL || !previewFiles["/App.tsx"]?.trim()) {
    return <p className="preview-error" role="alert">This version is missing the React preview entry file.</p>;
  }

  return (
    <div className="project-preview">
      <div className="preview-controls">
        <span>{candidateId ? "Candidate preview" : isDraft ? "Unsaved preview" : isStarter ? "Starter preview" : "Project preview"}</span>
        <button type="button" className="secondary-button" onClick={() => setReloadCount((count) => count + 1)}>
          Reload preview
        </button>
      </div>
      <SandpackProvider
        key={`${projectId}:${candidateId ?? versionId ?? "starter"}:${reloadCount}`}
        template="react-ts"
        files={previewFiles}
        options={{ bundlerURL, initMode: "immediate", bundlerTimeOut: 20_000 }}
      >
        <PreviewFrame onOutcome={onOutcome} />
      </SandpackProvider>
    </div>
  );
}
