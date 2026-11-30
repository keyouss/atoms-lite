/// <reference types="vite/client" />
import { typescript } from "monaco-editor";
import EditorWorker from "monaco-editor/editor/editor.worker.js?worker";
import TypeScriptWorker from "monaco-editor/language/typescript/ts.worker.js?worker";
import CssWorker from "monaco-editor/language/css/css.worker.js?worker";
import JsonWorker from "monaco-editor/language/json/json.worker.js?worker";

self.MonacoEnvironment = {
  getWorker(_moduleId, label) {
    if (label === "javascript" || label === "typescript") return new TypeScriptWorker();
    if (label === "css") return new CssWorker();
    if (label === "json") return new JsonWorker();
    return new EditorWorker();
  },
};

typescript.typescriptDefaults.setCompilerOptions({
  ...typescript.typescriptDefaults.getCompilerOptions(),
  jsx: typescript.JsxEmit.ReactJSX,
  target: typescript.ScriptTarget.ESNext,
});
// The client editor lacks the Sandpack template's installed package type declarations.
typescript.typescriptDefaults.setDiagnosticsOptions({ noSemanticValidation: true });

export function monacoLanguage(path: string): string {
  if (path.endsWith(".css")) return "css";
  return path.endsWith(".json") ? "json" : "typescript";
}
