import { lazy, Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, errorMessage, getProject, type Project } from "./api";
import { VersionHistory } from "./VersionHistory";
import {
  isPending,
  latestRun,
  projectMessages,
  stageLabels,
  streamGeneration,
  type GenerationRun,
  type Message,
} from "./generationApi";

const ProjectPreview = lazy(async () => ({ default: (await import("./preview")).ProjectPreview }));

interface WorkspaceProps {
  project: Project;
  onProjectUpdated: (project: Project) => void;
}

export function ProjectWorkspace({ project, onProjectUpdated }: WorkspaceProps) {
  const { id } = project;
  const lifetime = useRef<AbortController | null>(null);
  const submitting = useRef(false);
  const pollProgress = useRef({ stage: "", checks: 0 });
  const [messages, setMessages] = useState<Message[]>([]);
  const [run, setRun] = useState<GenerationRun | null>(null);
  const [draft, setDraft] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [needsRefresh, setNeedsRefresh] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;

    async function load() {
      try {
        const savedRun = await latestRun(id, signal);
        const [history, snapshot] = await Promise.all([
          projectMessages(id, signal),
          getProject(id, signal),
        ]);
        if (signal.aborted) return;
        setMessages(history);
        setRun(savedRun);
        onProjectUpdated(snapshot);
        setNeedsRefresh(false);
      } catch (cause) {
        if (signal.aborted) return;
        setNotice(errorMessage(cause));
        setNeedsRefresh(true);
      } finally {
        if (!signal.aborted) setLoading(false);
      }
    }

    void load();
    return () => controller.abort();
  }, [id, loadAttempt, onProjectUpdated]);

  useEffect(() => {
    if (!run || !isPending(run) || loading || sending || needsRefresh) return;
    const expectedId = run.id;
    const controller = new AbortController();
    const { signal } = controller;

    async function checkRun() {
      try {
        const savedRun = await latestRun(id, signal);
        if (!savedRun || savedRun.id !== expectedId) {
          throw new Error("Previously observed run is unavailable.");
        }
        if (!isPending(savedRun)) {
          const [history, snapshot] = await Promise.all([
            projectMessages(id, signal),
            getProject(id, signal),
          ]);
          if (signal.aborted) return;
          setMessages(history);
          onProjectUpdated(snapshot);
        }
        if (signal.aborted) return;
        setRun(savedRun);
        setNotice("");
        const stage = `${savedRun.id}:${savedRun.status}`;
        const checks = pollProgress.current.stage === stage ? pollProgress.current.checks + 1 : 0;
        pollProgress.current = { stage, checks };
        if (isPending(savedRun) && checks >= 100) {
          setNotice("The saved run has not progressed. Refresh activity to check again.");
          setNeedsRefresh(true);
        }
      } catch (cause) {
        if (signal.aborted) return;
        setNotice(errorMessage(cause));
        setNeedsRefresh(true);
      }
    }

    const timer = window.setTimeout(() => void checkRun(), 1500);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [id, run, loading, sending, needsRefresh, onProjectUpdated]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const userMessage = draft.trim();
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || !userMessage || busy || submitting.current) return;

    const previousRunId = run?.id;
    const mode = project.current_version_id ? "modify" : "create";
    submitting.current = true;
    setSending(true);
    setNotice("");
    setRun(null);
    let acknowledged = false;
    try {
      try {
        await streamGeneration(id, { user_message: userMessage, mode }, (update) => {
          if (signal.aborted) return;
          acknowledged = true;
          setRun(update);
          setDraft("");
        });
      } catch (cause) {
        if (signal.aborted) return;
        if (cause instanceof ApiError && cause.status < 500 && cause.status !== 409) {
          setRun(run);
          setNotice(errorMessage(cause));
          return;
        }
        const savedRun = await latestRun(id, signal);
        if (signal.aborted) return;
        if (!savedRun || (!acknowledged && savedRun.id === previousRunId)) {
          setRun(savedRun);
          setNotice(cause instanceof ApiError ? errorMessage(cause) : "The connection was interrupted before the server confirmed a new run.");
          return;
        }
        setRun(savedRun);
        if (cause instanceof ApiError && cause.status === 409) {
          setNotice(errorMessage(cause));
        } else {
          setDraft("");
        }
        if (isPending(savedRun)) return;
      }

      const [history, snapshot] = await Promise.all([
        projectMessages(id, signal),
        getProject(id, signal),
      ]);
      if (!signal.aborted) {
        setMessages(history);
        onProjectUpdated(snapshot);
      }
    } catch (cause) {
      if (!signal.aborted) {
        setNotice(errorMessage(cause));
        setNeedsRefresh(true);
      }
    } finally {
      if (!signal.aborted) {
        submitting.current = false;
        setSending(false);
      }
    }
  }

  function refreshActivity() {
    pollProgress.current = { stage: "", checks: 0 };
    setLoading(true);
    setNotice("");
    setLoadAttempt((attempt) => attempt + 1);
  }

  const busy = loading || sending || needsRefresh || isPending(run);
  const stage = run ? stageLabels[run.status] : sending ? "Connecting to generation…" : "";
  const isModification = Boolean(project.current_version_id);

  return (
    <div className="project-workspace">
      <section className="conversation-panel" aria-labelledby="conversation-heading">
        <h3 id="conversation-heading">Conversation</h3>
        {loading && <p role="status">Loading activity…</p>}
        {!loading && messages.length === 0 && <p>Describe the app you want to build.</p>}
        {messages.length > 0 && (
          <ol className="message-list">
            {messages.map((message) => (
              <li key={message.id}>
                <strong>{message.role === "user" ? "You" : "Atoms Lite"}</strong>
                <p>{message.content}</p>
              </li>
            ))}
          </ol>
        )}
        {stage && <p className="run-stage" role="status">{stage}</p>}
        {run?.error && <p className="workspace-error" role="alert">{run.error.message}</p>}
        {notice && <p className="workspace-error" role="alert">{notice}</p>}
        {needsRefresh && (
          <button type="button" className="secondary-button" disabled={loading} onClick={refreshActivity}>
            Refresh activity
          </button>
        )}
        <form className="prompt-form" onSubmit={submit}>
          <label htmlFor="generation-prompt">Prompt</label>
          <textarea
            id="generation-prompt"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            rows={4}
            maxLength={6000}
            placeholder={isModification ? "e.g. Add a search field to the task list." : "e.g. Build a task manager with filters and summary counts."}
            disabled={busy}
            required
          />
          <button className="primary-button" disabled={busy || !draft.trim()}>
            {isModification ? "Apply change" : "Generate app"}
          </button>
        </form>
      </section>

      <section className="preview-panel" aria-labelledby="preview-heading">
        <h3 id="preview-heading">Preview</h3>
        <Suspense fallback={<p role="status">Loading preview tools…</p>}>
          <ProjectPreview projectId={project.id} versionId={project.current_version_id} files={project.files} />
        </Suspense>
        <VersionHistory
          projectId={project.id}
          currentVersionId={project.current_version_id}
          busy={busy}
          onRestored={onProjectUpdated}
        />
      </section>
    </div>
  );
}
