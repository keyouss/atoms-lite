import { SandpackProvider, useSandpackClient } from "@codesandbox/sandpack-react";
import { useEffect, useState } from "react";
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

function PreviewFrame() {
  const { iframe, listen, sandpack } = useSandpackClient();
  const [loading, setLoading] = useState(true);

  useEffect(() => listen((message) => {
    if (message.type === "start") setLoading(true);
    if (message.type === "done") setLoading(false);
  }), [listen]);

  const error = sandpack.status === "timeout"
    ? "Could not connect to the Sandpack runtime. Reload the preview to retry."
    : sandpack.error?.message.slice(0, 1000);

  return (
    <div className="preview-runtime">
      <iframe
        ref={iframe}
        title="Application preview"
        className="preview-frame"
        sandbox="allow-scripts allow-same-origin allow-forms"
        referrerPolicy="no-referrer"
      />
      {error ? <p className="preview-error" role="alert">{error}</p> : loading && (
        <p className="preview-loading" role="status">Loading preview…</p>
      )}
    </div>
  );
}

function ReadOnlyFiles({ files }: { files: Readonly<Record<string, string>> }) {
  const [selected, setSelected] = useState("/App.tsx");
  const paths = Object.keys(files).sort();

  return (
    <details className="preview-files">
      <summary>Files</summary>
      <label>
        <span>Source file</span>
        <select value={selected} onChange={(event) => setSelected(event.target.value)}>
          {paths.map((path) => <option key={path}>{path}</option>)}
        </select>
      </label>
      <pre><code>{files[selected]}</code></pre>
    </details>
  );
}

export function ProjectPreview({
  projectId,
  versionId,
  files,
}: {
  projectId: string;
  versionId: string | null;
  files: Readonly<Record<string, string>>;
}) {
  const [reloadCount, setReloadCount] = useState(0);
  const bundlerURL = projectBundlerUrl(projectId);
  const isStarter = versionId === null;
  const previewFiles = isStarter ? starterFiles : files;

  if (!bundlerURL || !previewFiles["/App.tsx"]?.trim()) {
    return <p className="preview-error" role="alert">This version is missing the React preview entry file.</p>;
  }

  return (
    <div className="project-preview">
      <div className="preview-controls">
        <span>{isStarter ? "Starter preview" : "Project preview"}</span>
        <button type="button" className="secondary-button" onClick={() => setReloadCount((count) => count + 1)}>
          Reload preview
        </button>
      </div>
      <SandpackProvider
        key={`${projectId}:${versionId ?? "starter"}:${reloadCount}`}
        template="react-ts"
        files={previewFiles}
        options={{ bundlerURL, initMode: "immediate", bundlerTimeOut: 20_000 }}
      >
        <PreviewFrame />
      </SandpackProvider>
      {!isStarter && <ReadOnlyFiles key={versionId} files={files} />}
    </div>
  );
}
