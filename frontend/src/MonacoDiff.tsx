import { useEffect, useRef } from "react";
import { editor } from "monaco-editor";
import { monacoLanguage } from "./monaco";

export default function MonacoDiff({ path, before, after }: { path: string; before: string; after: string }) {
  const host = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!host.current) return;
    const language = monacoLanguage(path);
    const original = editor.createModel(before, language);
    const modified = editor.createModel(after, language);
    const diff = editor.createDiffEditor(host.current, {
      automaticLayout: true,
      readOnly: true,
      originalEditable: false,
      originalAriaLabel: `Before: ${path}`,
      modifiedAriaLabel: `After: ${path}`,
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      diffWordWrap: "on",
    });
    diff.setModel({ original, modified });
    return () => {
      diff.dispose();
      original.dispose();
      modified.dispose();
    };
  }, [path, before, after]);

  return <div className="monaco-host version-diff" ref={host} />;
}
