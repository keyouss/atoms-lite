import { lazy, Suspense, useEffect, useMemo, useRef, useState, type CSSProperties, type FormEvent } from "react";
import { ApiError, errorMessage, exportVersionPath, getProject, saveProjectFiles, type Project } from "./api";
import { AgentProgress } from "./AgentProgress";
import { PaneResizeHandle } from "./PaneResizeHandle";
import { SourceWorkspace } from "./SourceWorkspace";
import { VersionHistory } from "./VersionHistory";
import { fileChanges, validateDraft, type FileMap } from "./workspaceFiles";
import {
  isPending,
  getPreviewCandidate,
  latestRun,
  projectMessages,
  reportPreview,
  stageLabels,
  streamGeneration,
  streamRepair,
  type GenerationRun,
  type Message,
  type PreviewCandidate,
  type PreviewOutcome,
  type RepairRequest,
} from "./generationApi";

const ProjectPreview = lazy(async () => ({ default: (await import("./preview")).ProjectPreview }));

interface WorkspaceProps {
  project: Project;
  onProjectUpdated: (project: Project) => void;
  onDirtyChange: (dirty: boolean) => void;
}

interface SourceDraft {
  baseVersionId: string | null;
  baseFiles: FileMap;
  files: FileMap;
}

export function ProjectWorkspace({ project, onProjectUpdated, onDirtyChange }: WorkspaceProps) {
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
  const [showHistory, setShowHistory] = useState(false);
  const [sourceWidth, setSourceWidth] = useState(46.3);
  const [sourceDraft, setSourceDraft] = useState<SourceDraft | null>(null);
  const [saveNotice, setSaveNotice] = useState("");
  const [saving, setSaving] = useState(false);
  const savingFiles = useRef(false);
  const [loadedCandidate, setLoadedCandidate] = useState<PreviewCandidate | null>(null);
  const previewReporting = useRef<string | null>(null);
  const locallyRequestedRepair = useRef<string | null>(null);
  const candidateId = run?.candidate_id;
  const runId = run?.id;
  const candidate = !needsRefresh && candidateId && loadedCandidate?.id === candidateId ? loadedCandidate : null;

  const files = sourceDraft?.files ?? project.files;
  const operations = useMemo(() => sourceDraft ? fileChanges(sourceDraft.baseFiles, sourceDraft.files) : [], [sourceDraft]);
  const dirty = operations.length > 0;
  const draftIssue = useMemo(() => dirty ? validateDraft(files) : null, [dirty, files]);
  const [previewDraft, setPreviewDraft] = useState<SourceDraft | null>(null);
  const [previewEvidence, setPreviewEvidence] = useState<{
    target: SourceDraft | string | null;
    outcome: PreviewOutcome;
  } | null>(null);
  const liveDraft = dirty && !draftIssue && previewDraft?.baseVersionId === project.current_version_id ? previewDraft : null;
  const relevantPreview = previewEvidence && previewEvidence.target === (dirty ? sourceDraft : project.current_version_id)
    ? previewEvidence.outcome : null;
  const workspaceDiagnostic = relevantPreview?.outcome === "error" && relevantPreview.diagnostic.kind !== "unavailable"
    ? relevantPreview.diagnostic : null;
  const draftSaveIssue = draftIssue ?? (dirty && relevantPreview?.outcome !== "compiled"
    ? workspaceDiagnostic ? "Fix the preview error or choose Repair with AI." : "Wait for Sandpack to compile this draft." : null);

  function clearRepairedDraft(result: GenerationRun | null) {
    if (result?.status !== "ready" || result.id !== locallyRequestedRepair.current) return;
    setSourceDraft(null);
    setPreviewDraft(null);
    setSaveNotice("Files saved.");
    locallyRequestedRepair.current = null;
  }

  useEffect(() => {
    if (!dirty || draftIssue) return;
    const timer = window.setTimeout(() => setPreviewDraft(sourceDraft), 400);
    return () => window.clearTimeout(timer);
  }, [dirty, draftIssue, sourceDraft]);

  useEffect(() => {
    onDirtyChange(dirty);
    if (!dirty) return;
    function beforeUnload(event: BeforeUnloadEvent) { event.preventDefault(); event.returnValue = ""; }
    window.addEventListener("beforeunload", beforeUnload);
    return () => {
      window.removeEventListener("beforeunload", beforeUnload);
      onDirtyChange(false);
    };
  }, [dirty, onDirtyChange]);

  useEffect(() => {
    if (!candidateId || !runId || needsRefresh) return;
    const controller = new AbortController();
    void getPreviewCandidate(id, runId, controller.signal).then((result) => {
      if (!controller.signal.aborted && result.id === candidateId) setLoadedCandidate(result);
    }).catch((cause) => {
      if (!controller.signal.aborted) {
        setNotice(errorMessage(cause));
        setNeedsRefresh(true);
      }
    });
    return () => controller.abort();
  }, [id, runId, candidateId, needsRefresh]);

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
        clearRepairedDraft(savedRun);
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
          clearRepairedDraft(savedRun);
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

  async function submitRun(userMessage: string, repair?: RepairRequest) {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || (!userMessage && !repair) || busy || (!repair && dirty)
      || submitting.current || savingFiles.current) return;

    const previousRunId = run?.id;
    const mode = project.current_version_id ? "modify" : "create";
    submitting.current = true;
    setSending(true);
    setShowHistory(false);
    setNotice("");
    setRun(null);
    let acknowledged = false;
    try {
      try {
        const receiveRun = (update: GenerationRun) => {
          if (signal.aborted) return;
          acknowledged = true;
          if (repair) locallyRequestedRepair.current = update.id;
          setRun(update);
          if (!repair) setDraft("");
        };
        if (repair) await streamRepair(id, repair, receiveRun);
        else await streamGeneration(id, {
          user_message: userMessage, mode, workspace: true, base_version_id: project.current_version_id,
        }, receiveRun);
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
          if (repair && savedRun.manual_repair) locallyRequestedRepair.current = savedRun.id;
          if (!repair) setDraft("");
        }
        if (isPending(savedRun)) return;
        clearRepairedDraft(savedRun);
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

  function changeSource(next: FileMap) {
    if (busy || savingFiles.current) return;
    setSaveNotice("");
    setSourceDraft((current) => {
      const base = current ?? { baseVersionId: project.current_version_id, baseFiles: project.files };
      return fileChanges(base.baseFiles, next).length > 0 ? { ...base, files: next } : null;
    });
  }

  async function saveSource() {
    const signal = lifetime.current?.signal;
    if (!signal || signal.aborted || !sourceDraft || !dirty || draftSaveIssue || busy || savingFiles.current) return;
    savingFiles.current = true;
    setSaving(true);
    setSaveNotice("");
    try {
      const snapshot = await saveProjectFiles(id, sourceDraft.baseVersionId, operations, signal);
      if (signal.aborted) return;
      onProjectUpdated(snapshot);
      setSourceDraft(null);
      setPreviewDraft(null);
      setSaveNotice("Files saved.");
    } catch (cause) {
      if (!signal.aborted) setSaveNotice(errorMessage(cause));
    } finally {
      savingFiles.current = false;
      if (!signal.aborted) setSaving(false);
    }
  }

  async function recordPreview(outcome: PreviewOutcome) {
    const signal = lifetime.current?.signal;
    if (!candidate || !runId || !signal || signal.aborted || previewReporting.current === candidate.id) return;
    previewReporting.current = candidate.id;
    try {
      const observed = await reportPreview(id, runId, candidate.id, outcome, signal);
      if (signal.aborted) return;
      if (observed.status === "ready") {
        const [history, snapshot] = await Promise.all([projectMessages(id, signal), getProject(id, signal)]);
        if (signal.aborted) return;
        setMessages(history);
        onProjectUpdated(snapshot);
        clearRepairedDraft(observed);
      }
      setRun(observed);
    } catch (cause) {
      if (!signal.aborted) {
        setNotice(errorMessage(cause));
        setNeedsRefresh(true);
      }
    } finally {
      if (previewReporting.current === candidate.id) previewReporting.current = null;
    }
  }

  const busy = loading || sending || saving || needsRefresh || isPending(run);
  const stage = run ? stageLabels[run.status] : sending ? "Connecting to generation…" : "";
  const isModification = Boolean(project.current_version_id);
  const repairable = workspaceDiagnostic || (!dirty && run?.status === "failed" && run.failed_candidate);

  function repairPreview() {
    const base_version_id = sourceDraft ? sourceDraft.baseVersionId : project.current_version_id;
    if (workspaceDiagnostic) {
      void submitRun("", { base_version_id, operations, diagnostic: workspaceDiagnostic });
    } else if (!dirty && run?.status === "failed" && run.failed_candidate) {
      void submitRun("", { base_version_id, failed_run_id: run.id });
    }
  }

  function handlePreviewOutcome(outcome: PreviewOutcome) {
    if (candidate) void recordPreview(outcome);
    else setPreviewEvidence({ target: liveDraft ?? project.current_version_id, outcome });
  }

  return (
    <div className="project-workspace" style={{
      "--source-size": `${sourceWidth * 0.027}fr`, "--preview-size": `${(100 - sourceWidth) * 0.027}fr`,
    } as CSSProperties}>
      <div className="workbench-toolbar">
        <span className="version-label" title={project.current_version_id ?? undefined}>
          {project.current_version_id ? `Current version ${project.current_version_id.slice(0, 8)}` : "No saved version"}
        </span>
        <div role="group" aria-label="Workbench view">
          <button type="button" className="secondary-button" aria-pressed={!showHistory}
            onClick={() => setShowHistory(false)}>Preview</button>
          <button type="button" className="secondary-button" aria-pressed={showHistory}
            onClick={() => setShowHistory(true)}>History</button>
          {project.current_version_id && <a className="secondary-button download-link"
            href={exportVersionPath(id, project.current_version_id)} download>Export ZIP</a>}
        </div>
      </div>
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
        {run && run.repair_count > 0 && <p className="run-stage">Repair attempt {run.repair_count} of 3</p>}
        {run && <AgentProgress key={run.id} run={run} />}
        {run?.error && <p className="workspace-error" role="alert">{run.error.message}</p>}
        {run?.preview_diagnostic && <pre className="run-diagnostic">{run.preview_diagnostic.message}</pre>}
        {notice && <p className="workspace-error" role="alert">{notice}</p>}
        {needsRefresh && (
          <button type="button" className="secondary-button" disabled={loading} onClick={refreshActivity}>
            Refresh activity
          </button>
        )}
        <form className="prompt-form" onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          void submitRun(draft.trim());
        }}>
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
          <button className="primary-button" disabled={busy || dirty || !draft.trim()}>
            {isModification ? "Apply change" : "Generate app"}
          </button>
        </form>
      </section>

      <SourceWorkspace projectId={id} files={candidate?.files ?? files}
        savedFiles={candidate?.files ?? sourceDraft?.baseFiles ?? project.files}
        readOnly={busy} saving={saving} dirty={dirty} issue={draftSaveIssue} notice={saveNotice}
        onChange={changeSource} onSave={() => void saveSource()}
        onDiscard={() => { setSourceDraft(null); setPreviewDraft(null); setSaveNotice(""); }} />

      <PaneResizeHandle value={sourceWidth} onChange={setSourceWidth} />

      <section className="preview-panel" aria-label={showHistory ? "Project history" : "Application preview panel"}>
        <div hidden={showHistory}>
          <div className="pane-heading">
            <h3 id="preview-heading">Preview</h3>
            {repairable && <button type="button" className="secondary-button" disabled={busy}
              onClick={repairPreview}>Repair with AI</button>}
          </div>
          <Suspense fallback={<p role="status">Loading preview tools…</p>}>
            <ProjectPreview projectId={id} versionId={project.current_version_id}
              files={candidate?.files ?? liveDraft?.files ?? project.files} isDraft={Boolean(liveDraft)}
              candidateId={candidate?.id} onOutcome={handlePreviewOutcome} />
          </Suspense>
        </div>
        {showHistory && (
          <VersionHistory projectId={project.id} currentVersionId={project.current_version_id} currentFiles={project.files}
            busy={busy || dirty} onRestored={onProjectUpdated} />
        )}
      </section>
    </div>
  );
}
