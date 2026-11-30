import { useEffect, useId, useRef, useState } from "react";
import { apiRequest, errorMessage, exportVersionPath, projectPath, type Project } from "./api";
import { VersionChanges } from "./VersionChanges";
import type { FileMap } from "./workspaceFiles";
import "./version-history.css";

interface Version {
  id: string;
  version_number: number;
  created_at: string;
  summary: string;
  created_from_version_id: string | null;
}

interface VersionDetail extends Version {
  files: Record<string, string>;
}

interface VersionHistoryProps {
  projectId: string;
  currentVersionId: string | null;
  currentFiles: FileMap;
  busy: boolean;
  onRestored: (project: Project) => void;
}

const displayDate = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

export function VersionHistory({ projectId, currentVersionId, currentFiles, busy, onRestored }: VersionHistoryProps) {
  const heading = useId();
  const fileControl = useId();
  const endpoint = `${projectPath(projectId)}/versions` as const;
  const componentLife = useRef<AbortController | null>(null);
  const restoringRef = useRef(false);
  const [versions, setVersions] = useState<Version[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [retryCount, setRetryCount] = useState(0);
  const [inspectionId, setInspectionId] = useState<string | null>(null);
  const [inspectionMode, setInspectionMode] = useState<"files" | "diff">("files");
  const [inspection, setInspection] = useState<VersionDetail | null>(null);
  const [inspectionError, setInspectionError] = useState("");
  const [filePath, setFilePath] = useState("");
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [restoring, setRestoring] = useState(false);
  const [restoreError, setRestoreError] = useState("");
  const [restored, setRestored] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    componentLife.current = controller;
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    setLoading(true);
    setListError("");

    async function loadVersions() {
      try {
        const result = await apiRequest<{ versions: Version[] }>(endpoint, { signal });
        if (!signal.aborted) setVersions(result.versions);
      } catch (cause) {
        if (!signal.aborted) setListError(errorMessage(cause));
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }

    void loadVersions();
    return () => controller.abort();
  }, [endpoint, currentVersionId, retryCount]);

  useEffect(() => {
    if (!inspectionId) return;
    const controller = new AbortController();
    const { signal } = controller;
    const path = `${endpoint}/${encodeURIComponent(inspectionId)}` as const;

    async function loadInspection() {
      try {
        const snapshot = await apiRequest<VersionDetail>(path, { signal });
        if (signal.aborted) return;
        setInspection(snapshot);
        setFilePath(Object.keys(snapshot.files).sort()[0] ?? "");
      } catch (cause) {
        if (!signal.aborted) setInspectionError(errorMessage(cause));
      }
    }

    void loadInspection();
    return () => controller.abort();
  }, [endpoint, inspectionId]);

  function toggleInspection(id: string, mode: "files" | "diff") {
    if (inspectionId === id && inspectionMode !== mode) { setInspectionMode(mode); return; }
    setInspection(null);
    setInspectionError("");
    setInspectionMode(mode);
    setInspectionId((previous) => previous === id ? null : id);
  }

  async function restore(id: string) {
    const signal = componentLife.current?.signal;
    if (!signal || signal.aborted || busy || restoringRef.current || id === currentVersionId) return;
    restoringRef.current = true;
    setRestoring(true);
    setRestoreError("");
    setRestored(false);

    try {
      const updated = await apiRequest<Project>(`${endpoint}/${encodeURIComponent(id)}/restore`, { method: "POST" });
      if (signal.aborted) return;
      onRestored(updated);
      setConfirmId(null);
      setRestored(true);
    } catch (cause) {
      if (!signal.aborted) setRestoreError(errorMessage(cause));
    } finally {
      if (!signal.aborted) {
        restoringRef.current = false;
        setRestoring(false);
      }
    }
  }

  return (
    <section className="version-history" aria-labelledby={heading}>
      <h3 id={heading}>Version history</h3>
      {loading && <p role="status">Loading versions…</p>}
      {listError && (
        <>
          <p role="alert" className="workspace-error">{listError}</p>
          <button className="secondary-button" type="button" onClick={() => setRetryCount((count) => count + 1)}>
            Reload versions
          </button>
        </>
      )}
      {restored && <p role="status">Restored as a new version.</p>}
      {!loading && !listError && versions.length === 0 && <p>No saved versions yet.</p>}
      {versions.length > 0 && (
        <ol className="version-list">
          {versions.map((version) => {
            const current = version.id === currentVersionId;
            const confirming = confirmId === version.id && !current;
            const inspecting = inspectionId === version.id;
            const showFiles = inspecting && (inspectionMode === "files" || current);
            const showDiff = inspecting && inspectionMode === "diff" && !current;
            return (
              <li key={version.id} className="version-entry" aria-current={current ? "true" : undefined}>
                <div className="version-entry-heading">
                  <strong>Version {version.version_number}</strong>
                  {current && <span className="version-current">Current</span>}
                  <time dateTime={version.created_at}>{displayDate.format(new Date(version.created_at))}</time>
                </div>
                <p>{version.summary}</p>
                <div className="version-actions">
                  <button
                    type="button"
                    className="secondary-button"
                    aria-expanded={showFiles}
                    aria-label={`${showFiles ? "Hide" : "Inspect"} files for version ${version.version_number}`}
                    onClick={() => toggleInspection(version.id, "files")}
                  >
                    {showFiles ? "Hide files" : "Inspect files"}
                  </button>
                  {!current && <button type="button" className="secondary-button" aria-expanded={showDiff}
                    aria-label={`${showDiff ? "Hide" : "Compare"} changes for version ${version.version_number}`}
                    onClick={() => toggleInspection(version.id, "diff")}>
                    {showDiff ? "Hide Diff" : "Compare changes"}
                  </button>}
                  <a className="secondary-button download-link" href={exportVersionPath(projectId, version.id)} download
                    aria-label={`Download ZIP for version ${version.version_number}`}>ZIP</a>
                  {!current && !confirming && (
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={busy || restoring}
                      aria-label={`Restore version ${version.version_number}`}
                      onClick={() => {
                        setConfirmId(version.id);
                        setRestoreError("");
                        setRestored(false);
                      }}
                    >
                      Restore…
                    </button>
                  )}
                </div>
                {confirming && (
                  <div className="restore-confirmation">
                    <p>Save a new version from version {version.version_number}?</p>
                    {restoreError && <p role="alert" className="workspace-error">{restoreError}</p>}
                    <div className="version-actions">
                      <button type="button" className="primary-button" disabled={busy || restoring} onClick={() => void restore(version.id)}>
                        {restoring ? "Restoring…" : "Restore as new version"}
                      </button>
                      <button type="button" className="secondary-button" disabled={restoring} onClick={() => setConfirmId(null)}>
                        Cancel
                      </button>
                    </div>
                  </div>
                )}
                {inspecting && (
                  <div className="version-inspection">
                    {inspectionError && <p role="alert" className="workspace-error">{inspectionError}</p>}
                    {!inspection && !inspectionError && <p role="status">Loading files…</p>}
                    {inspection && showDiff && <VersionChanges key={inspection.id} before={inspection.files}
                      after={currentFiles} version={inspection.version_number} />}
                    {inspection && showFiles && !filePath && <p>This version has no files.</p>}
                    {inspection && showFiles && filePath && (
                      <>
                        <label htmlFor={fileControl}>Saved file</label>
                        <select id={fileControl} value={filePath} onChange={(event) => setFilePath(event.target.value)}>
                          {Object.keys(inspection.files).sort().map((path) => <option key={path}>{path}</option>)}
                        </select>
                        <pre><code>{inspection.files[filePath]}</code></pre>
                      </>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
