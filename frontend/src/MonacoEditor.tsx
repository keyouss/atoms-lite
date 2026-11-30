import { useEffect, useRef } from "react";
import { KeyCode, KeyMod, Uri, editor } from "monaco-editor";
import { monacoLanguage } from "./monaco";

interface EditorProps {
  path: string;
  projectId: string;
  files: Readonly<Record<string, string>>;
  readOnly: boolean;
  onChange: (path: string, content: string) => void;
  onSave: () => void;
}

export default function MonacoEditor({ path, projectId, files, readOnly, onChange, onSave }: EditorProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const instance = useRef<editor.IStandaloneCodeEditor | null>(null);
  const models = useRef(new Map<string, editor.ITextModel>());
  const viewStates = useRef(new Map<string, editor.ICodeEditorViewState | null>());
  const handlers = useRef({ onChange, onSave });
  const syncing = useRef(false);

  useEffect(() => { handlers.current = { onChange, onSave }; }, [onChange, onSave]);

  useEffect(() => {
    if (!host.current) return;
    const code = editor.create(host.current, {
      automaticLayout: true,
      fontSize: 13,
      model: null,
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      wordWrap: "on",
    });
    instance.current = code;
    const mountedModels = models.current;
    const mountedViews = viewStates.current;
    const changes = code.onDidChangeModelContent(() => {
      const model = code.getModel();
      if (model && !syncing.current) handlers.current.onChange(model.uri.path, model.getValue());
    });
    const save = code.addAction({
      id: "atoms.saveFiles",
      label: "Save project files",
      keybindings: [KeyMod.CtrlCmd | KeyCode.KeyS],
      run: () => handlers.current.onSave(),
    });
    return () => {
      save.dispose();
      changes.dispose();
      code.dispose();
      for (const model of mountedModels.values()) model.dispose();
      mountedModels.clear();
      mountedViews.clear();
      instance.current = null;
    };
  }, []);

  useEffect(() => {
    const code = instance.current;
    if (!code) return;
    syncing.current = true;
    try {
      for (const [filePath, content] of Object.entries(files)) {
        const existing = models.current.get(filePath);
        if (existing) {
          if (existing.getValue() !== content) existing.setValue(content);
        } else {
          const uri = Uri.from({ scheme: "file", authority: projectId, path: filePath });
          models.current.set(filePath, editor.createModel(content, monacoLanguage(filePath), uri));
        }
      }
      const current = code.getModel();
      const next = models.current.get(path) ?? null;
      if (current !== next) {
        if (current) viewStates.current.set(current.uri.path, code.saveViewState());
        code.setModel(next);
        const view = viewStates.current.get(path);
        if (view) code.restoreViewState(view);
      }
      for (const [filePath, model] of models.current) {
        if (Object.hasOwn(files, filePath)) continue;
        model.dispose();
        models.current.delete(filePath);
        viewStates.current.delete(filePath);
      }
    } finally {
      syncing.current = false;
    }
  }, [path, projectId, files]);

  useEffect(() => {
    instance.current?.updateOptions({ readOnly, ariaLabel: `Code editor for ${path}` });
  }, [path, readOnly]);

  return <div className="monaco-host" ref={host} />;
}
