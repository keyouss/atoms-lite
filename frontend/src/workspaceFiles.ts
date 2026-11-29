import type { FileOperation } from "./api";

export type FileMap = Readonly<Record<string, string>>;

export function fileChanges(before: FileMap, after: FileMap): FileOperation[] {
  const operations: FileOperation[] = [];
  for (const path of Object.keys(before)) {
    if (!Object.hasOwn(after, path)) operations.push({ tool: "delete_file", path });
  }
  for (const [path, content] of Object.entries(after)) {
    if (!Object.hasOwn(before, path)) operations.push({ tool: "create_file", path, content });
    else if (content !== before[path]) operations.push({ tool: "update_file", path, content });
  }
  return operations;
}

export function validateNewPath(path: string, files: FileMap, original?: string): string | null {
  const key = path.toLowerCase();
  const segments = key.slice(1).split("/");
  const isReserved = (part: string) => /^((con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)|node_modules$|(?:package(?:-lock)?|[tj]sconfig)\.json$)/.test(part);
  if (path.length > 160 || !path.startsWith("/") || !/\.(ts|tsx|css|json)$/.test(path)
    || key === "/index.ts" || key === "/index.tsx"
    || segments.some((part) => !/^[a-z0-9_][a-z0-9_.-]{0,63}$/.test(part) || part.endsWith(".") || isReserved(part))) {
    return "Enter a supported path, such as /components/Item.tsx.";
  }
  for (const existing of Object.keys(files)) {
    if (existing === original) continue;
    const other = existing.toLowerCase();
    if (key === other || key.startsWith(`${other}/`) || other.startsWith(`${key}/`)) {
      return "This path conflicts with an existing file or directory.";
    }
  }
  return null;
}

export function validateDraft(files: FileMap): string | null {
  if (!files["/App.tsx"]?.trim()) return "Add code to /App.tsx to update preview or save.";
  const contents = Object.values(files);
  if (contents.length > 24) return "Keep the workspace to 24 files or fewer.";
  const encoder = new TextEncoder();
  let totalBytes = 0;
  for (const text of contents) {
    const bytes = encoder.encode(text).length;
    if (bytes > 32 * 1024 || text.includes("\0")) return "Each file must be at most 32 KiB and contain no NUL characters.";
    totalBytes += bytes;
  }
  return totalBytes > 72 * 1024 ? "Keep all source files together below 72 KiB." : null;
}
