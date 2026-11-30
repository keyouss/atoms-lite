import { lazy, Suspense, useId, useMemo, useState } from "react";
import type { FileMap } from "./workspaceFiles";

const MonacoDiff = lazy(() => import("./MonacoDiff"));

const changeLabels = { added: "Added", modified: "Modified", deleted: "Deleted" } as const;

export function VersionChanges({ before, after, version }: { before: FileMap; after: FileMap; version: number }) {
  const [path, setPath] = useState("");
  const selectId = useId();
  const changes = useMemo(() => {
    const paths = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort();
    return paths.flatMap((name) => {
      if (before[name] === after[name]) return [];
      const status = !Object.hasOwn(before, name) ? "added" : !Object.hasOwn(after, name) ? "deleted" : "modified";
      return [{ name, status } as const];
    });
  }, [before, after]);
  const current = changes.find((change) => change.name === path) ?? changes[0];
  if (!current) return <p>No file changes between version {version} and the current version.</p>;

  return (
    <div className="version-changes">
      <p>Version {version} → Current version</p>
      <label htmlFor={selectId}>Changed file</label>
      <select id={selectId} value={current.name} onChange={(event) => setPath(event.target.value)}>
        {changes.map(({ name, status }) => <option value={name} key={name}>{changeLabels[status]} · {name}</option>)}
      </select>
      <Suspense fallback={<p role="status">Loading Diff…</p>}>
        <MonacoDiff path={current.name} before={before[current.name] ?? ""} after={after[current.name] ?? ""} />
      </Suspense>
    </div>
  );
}
