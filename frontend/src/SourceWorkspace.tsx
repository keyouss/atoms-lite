import { lazy, Suspense, useMemo, useState, type FormEvent } from "react";
import { validateNewPath, type FileMap } from "./workspaceFiles";

const MonacoEditor = lazy(() => import("./MonacoEditor"));

type FileTreeNode = {
  name: string;
  path: string;
  children: Map<string, FileTreeNode> | null;
};

function toFileTree(paths: readonly string[]): Map<string, FileTreeNode> {
  const roots = new Map<string, FileTreeNode>();
  for (const path of paths) {
    const segments = path.slice(1).split("/");
    let directory = roots;
    let prefix = "";
    segments.forEach((name, index) => {
      prefix += `/${name}`;
      const isFile = index === segments.length - 1;
      const key = isFile ? name : `${name}/`;
      let node = directory.get(key);
      if (!node) {
        node = { name, path: prefix, children: isFile ? null : new Map() };
        directory.set(key, node);
      }
      if (node.children) directory = node.children;
    });
  }
  return roots;
}

function FileTree({ nodes, selected, dirtyPaths, onSelect }: {
  nodes: Map<string, FileTreeNode>;
  selected: string;
  dirtyPaths: ReadonlySet<string>;
  onSelect: (path: string) => void;
}) {
  const sorted = [...nodes.values()].sort((a, b) =>
    Number(Boolean(b.children)) - Number(Boolean(a.children)) || a.name.localeCompare(b.name)
  );
  return (
    <ul className="file-tree">
      {sorted.map((node) => (
        <li key={node.children ? `${node.path}/` : node.path}>
          {node.children ? (
            <details open>
              <summary>{node.name}</summary>
              <FileTree nodes={node.children} selected={selected} dirtyPaths={dirtyPaths} onSelect={onSelect} />
            </details>
          ) : (
            <button type="button" title={node.path} aria-current={selected === node.path ? "true" : undefined}
              onClick={() => onSelect(node.path)}>
              {node.name}
              {dirtyPaths.has(node.path) && <span className="file-dirty" aria-label="Unsaved"> ●</span>}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

interface SourceProps {
  projectId: string;
  files: FileMap;
  savedFiles: FileMap;
  readOnly: boolean;
  saving: boolean;
  dirty: boolean;
  issue: string | null;
  notice: string;
  onChange: (files: FileMap) => void;
  onSave: () => void;
  onDiscard: () => void;
}

export function SourceWorkspace({ projectId, files, savedFiles, readOnly, saving, dirty, issue, notice,
  onChange, onSave, onDiscard }: SourceProps) {
  const [selection, setSelection] = useState("/App.tsx");
  const [fileAction, setFileAction] = useState<"create" | "rename" | null>(null);
  const [pathInput, setPathInput] = useState("");
  const [pathIssue, setPathIssue] = useState("");
  const paths = useMemo(() => Object.keys(files).sort(), [files]);
  const tree = useMemo(() => toFileTree(paths), [paths]);
  const dirtyPaths = new Set(paths.filter((path) => files[path] !== savedFiles[path]));
  const current = Object.hasOwn(files, selection) ? selection : paths[0];

  function startAction(action: "create" | "rename") {
    setFileAction(action);
    setPathIssue("");
    setPathInput(action === "rename" ? current : paths.length ? "" : "/App.tsx");
  }

  function submitPath(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (readOnly || !fileAction) return;
    const nextPath = pathInput.trim();
    const original = fileAction === "rename" ? current : undefined;
    const error = validateNewPath(nextPath, files, original);
    if (error) { setPathIssue(error); return; }
    const next = { ...files };
    if (original) delete next[original];
    next[nextPath] = original ? files[original] : "";
    onChange(next);
    setSelection(nextPath);
    setFileAction(null);
  }

  function deleteSelectedFile() {
    const next = { ...files };
    delete next[current];
    onChange(next);
  }

  return (
    <section className="source-panel" aria-labelledby="source-heading">
      <div className="pane-heading">
        <h3 id="source-heading">Source</h3>
        <span>{saving ? "Saving…" : dirty ? "Unsaved changes" : readOnly ? "Read only" : ""}</span>
      </div>
      <div className="source-actions" aria-label="File actions" role="group">
        <button className="secondary-button" type="button" disabled={readOnly || paths.length >= 24}
          onClick={() => startAction("create")}>New file</button>
        <button className="secondary-button" type="button" disabled={readOnly || !current || current === "/App.tsx"}
          onClick={() => startAction("rename")}>Rename file</button>
        <button className="secondary-button" type="button" disabled={readOnly || !current || current === "/App.tsx"}
          onClick={deleteSelectedFile}>Delete file</button>
        <button className="primary-button" type="button" disabled={readOnly || !dirty || Boolean(issue)}
          onClick={onSave} title="Ctrl+S / Cmd+S">Save files</button>
        {dirty && <button className="secondary-button" type="button" disabled={readOnly} onClick={onDiscard}>Discard edits</button>}
      </div>
      {fileAction && (
        <form className="source-file-form" onSubmit={submitPath}>
          <label htmlFor="source-file-path">{fileAction === "create" ? "New file path" : "Rename selected file to"}</label>
          <input id="source-file-path" value={pathInput} onChange={(event) => setPathInput(event.target.value)}
            placeholder="/components/Item.tsx" disabled={readOnly} maxLength={160} required />
          <button className="primary-button" disabled={readOnly}>{fileAction === "create" ? "Add file" : "Apply name"}</button>
          <button className="secondary-button" type="button" onClick={() => { setFileAction(null); setPathIssue(""); }}>Cancel</button>
          {pathIssue && <p className="workspace-error" role="alert">{pathIssue}</p>}
        </form>
      )}
      {issue && <p className="workspace-error" role="status">{issue}</p>}
      {notice && <p className={notice === "Files saved." ? "source-save-status" : "workspace-error"}
        role={notice === "Files saved." ? "status" : "alert"}>{notice}</p>}
      {current ? (
        <div className="source-layout">
          <nav aria-label="Project files">
            <FileTree nodes={tree} selected={current} dirtyPaths={dirtyPaths} onSelect={(path) => {
              setSelection(path);
              setFileAction(null);
            }} />
          </nav>
          <div className="source-document">
            <div className="source-path" title={current}>{current}</div>
            <Suspense fallback={<p className="pane-empty" role="status">Loading editor…</p>}>
              <MonacoEditor path={current} projectId={projectId} files={files} readOnly={readOnly}
                onChange={(path, content) => onChange({ ...files, [path]: content })} onSave={onSave} />
            </Suspense>
          </div>
        </div>
      ) : <p className="pane-empty">Generate an app or add a source file.</p>}
    </section>
  );
}
