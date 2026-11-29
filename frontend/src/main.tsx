import { useCallback, useEffect, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  createProject,
  errorMessage,
  getModelStatus,
  getProject,
  getSession,
  listProjects,
  renameProject,
  type Project,
  type ModelStatus,
} from "./api";
import { ConnectionChecks } from "./status";
import { ProjectWorkspace } from "./ProjectWorkspace";
import "./workspace.css";

function saveProjectSelection(project: Project | null) {
  const url = new URL(window.location.href);
  if (project) url.searchParams.set("project", project.id);
  else url.searchParams.delete("project");
  window.history.replaceState(null, "", url);
}

function ProjectNameForm({
  initialName = "",
  buttonText,
  disabled,
  onSave,
}: {
  initialName?: string;
  buttonText: string;
  disabled: boolean;
  onSave: (name: string) => Promise<boolean>;
}) {
  const [name, setName] = useState(initialName);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed && await onSave(trimmed)) setName("");
  }

  return (
    <form className="name-form" onSubmit={submit}>
      <label>
        <span>Project name</span>
        <input
          name="name"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="e.g. Task manager"
          required
          maxLength={100}
          disabled={disabled}
        />
      </label>
      <button className="primary-button" disabled={disabled || !name.trim()}>
        {buttonText}
      </button>
    </form>
  );
}

function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loading, setLoading] = useState(true);
  const [sessionReady, setSessionReady] = useState(false);
  const [pending, setPending] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [error, setError] = useState("");
  const [modelStatus, setModelStatus] = useState<ModelStatus | null>(null);
  const [sourceDirty, setSourceDirty] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void getModelStatus(controller.signal).then(setModelStatus).catch(() => undefined);
    return () => controller.abort();
  }, []);

  const updateProject = useCallback((updated: Project) => {
    const newer = (item: Project) =>
      item.id === updated.id && Date.parse(updated.updated_at) >= Date.parse(item.updated_at) ? updated : item;
    setProject((current) => current && newer(current));
    setProjects((previous) => previous.map(newer));
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function initialize() {
      try {
        await getSession(signal);
        const list = await listProjects(signal);
        const selectedId = new URLSearchParams(window.location.search).get("project");
        const selected = list.find((item) => item.id === selectedId) ?? list[0];
        const opened = selected ? await getProject(selected.id, signal) : null;
        if (signal.aborted) return;
        setProjects(list);
        setProject(opened);
        saveProjectSelection(opened);
        setSessionReady(true);
      } catch (cause) {
        if (!signal.aborted) setError(errorMessage(cause));
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }

    void initialize();
    return () => controller.abort();
  }, [loadAttempt]);

  function retry() {
    setLoading(true);
    setError("");
    setLoadAttempt((previous) => previous + 1);
  }

  function select(updated: Project) {
    setProject(updated);
    setRenaming(false);
    saveProjectSelection(updated);
  }

  async function run(action: () => Promise<void>) {
    setPending(true);
    setError("");
    try {
      await action();
      return true;
    } catch (cause) {
      setError(errorMessage(cause));
      return false;
    } finally {
      setPending(false);
    }
  }

  function add(name: string) {
    if (sourceDirty && !window.confirm("Leave this project and discard unsaved source edits?")) return Promise.resolve(false);
    return run(async () => {
      const created = await createProject(name);
      setProjects((previous) => [created, ...previous]);
      select(created);
    });
  }

  function openProject(id: string) {
    if (sourceDirty && !window.confirm("Leave this project and discard unsaved source edits?")) return;
    void run(async () => select(await getProject(id)));
  }

  function rename(current: Project, name: string) {
    return run(async () => {
      const updated = await renameProject(current.id, name);
      setProjects((previous) => [updated, ...previous.filter((item) => item.id !== updated.id)]);
      select(updated);
    });
  }

  return (
    <div className="workspace">
      <header className="workspace-topbar">
        <div className="sidebar-header">
          <span className="brand-mark" aria-hidden="true">A</span>
          <h1>Atoms Lite</h1>
        </div>
        <details className="project-menu" open={!project && sessionReady}>
          <summary className="secondary-button">Projects</summary>
          <div className="project-sidebar" aria-label="Project navigation">
            <div className="project-controls">
              <h2 id="project-list-heading">Projects</h2>
              <ProjectNameForm buttonText="Create project" disabled={!sessionReady || pending} onSave={add} />
            </div>
            <nav className="project-nav" aria-labelledby="project-list-heading">
              {!projects.length && <p>{loading ? "Loading projects…" : "No projects yet."}</p>}
              <ul>
                {projects.map((item) => (
                  <li key={item.id}>
                    <button className="project-button" aria-current={project?.id === item.id ? "true" : undefined}
                      disabled={pending || project?.id === item.id}
                      onClick={() => openProject(item.id)}>
                      {item.name}
                    </button>
                  </li>
                ))}
              </ul>
            </nav>
            <ConnectionChecks />
          </div>
        </details>
        {modelStatus && (
          <details className="model-menu">
            <summary className="secondary-button">{modelStatus.model || "Model setup"}</summary>
            <div className="model-details">
              <strong>{modelStatus.provider}</strong>
              <p>{modelStatus.configured ? "Configured on the server" : "Server model configuration required"}</p>
            </div>
          </details>
        )}
      </header>

      <main className="workspace-main" aria-busy={loading || pending}>
        <header className="workspace-header">
          <h2>{project?.name ?? "Workspace"}</h2>
          {project && !renaming && (
            <button className="secondary-button" disabled={pending} onClick={() => setRenaming(true)}>
              Rename project
            </button>
          )}
        </header>
        {error && <p className="workspace-error" role="alert">{error}</p>}
        {project && renaming && (
          <div className="rename-controls">
            <ProjectNameForm
              key={project.id}
              initialName={project.name}
              buttonText="Save name"
              disabled={pending}
              onSave={(name) => rename(project, name)}
            />
            <button className="secondary-button" disabled={pending} onClick={() => setRenaming(false)}>
              Cancel
            </button>
          </div>
        )}
        {loading && <p className="workspace-placeholder" role="status">Opening workspace…</p>}
        {!loading && !sessionReady && (
          <div className="workspace-placeholder">
            <button className="primary-button" onClick={retry}>Retry connection</button>
          </div>
        )}
        {sessionReady && (
          project ? <ProjectWorkspace key={project.id} project={project} onProjectUpdated={updateProject}
            onDirtyChange={setSourceDirty} /> : (
            <section className="workspace-placeholder" aria-labelledby="empty-workspace-heading">
              <h3 id="empty-workspace-heading">Start with a project</h3>
              <p>Open Projects, give your app a name, and create a project.</p>
            </section>
          )
        )}
      </main>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
