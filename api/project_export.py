import json
import re
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from pydantic import ValidationError

from api.generated_files import GeneratedApp
from api.http import ApiError

PACKAGE = {
    "name": "atoms-generated-app",
    "private": True,
    "version": "1.0.0",
    "type": "module",
    "engines": {"node": "^20.19.0 || >=22.12.0"},
    "scripts": {"dev": "vite", "build": "vite build", "preview": "vite preview"},
    "dependencies": {"react": "19.3.1", "react-dom": "19.3.1"},
    "devDependencies": {"typescript": "5.9.3", "vite": "8.4.0"},
}
TSCONFIG = {"compilerOptions": {"target": "ES2022", "jsx": "react-jsx", "moduleResolution": "Bundler", "module": "ESNext"}}
HTML = """<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Atoms Lite app</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/index.tsx"></script>
  </body>
</html>
"""
ENTRY = """import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";

createRoot(document.getElementById("root")!).render(<StrictMode><App /></StrictMode>);
"""
README = """# React app from Atoms Lite

Use Node.js 20.19+ or 22.12+. Install dependencies with `npm install`, then run
`npm run dev` and open the local URL shown by Vite. `npm run build` generates
the production files in `dist/`.

This archive contains the source of a saved project version. Data the app stores
in its original browser preview is stored separately from the source.
"""


def archive_name(project_name: str, number: int) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", project_name.lower()).strip("-")[:70].rstrip("-")
    return f"{slug or 'atoms-app'}-v{number}.zip"


def export_archive(files: dict[str, str]) -> bytes:
    try:
        GeneratedApp(summary="Export saved version", files=files)
    except ValidationError:
        raise ApiError(422, "invalid_export_files", "This version contains files that cannot be exported.") from None

    paths = {path.casefold() for path in files}
    for path in paths:
        components = path.split("/")
        if any("/".join(components[:index]) in paths for index in range(2, len(components))):
            raise ApiError(422, "invalid_export_files", "Resolve the file and directory name conflict before exporting.")

    entry = f'import "./styles.css";\n{ENTRY}' if "/styles.css" in files else ENTRY
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("package.json", json.dumps(PACKAGE, indent=2) + "\n")
        archive.writestr("tsconfig.json", json.dumps(TSCONFIG, indent=2) + "\n")
        archive.writestr("index.html", HTML)
        archive.writestr("index.tsx", entry)
        archive.writestr("README.md", README)
        for path, content in sorted(files.items()):
            archive.writestr(path[1:], content)
    return out.getvalue()
