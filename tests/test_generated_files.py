import json
import unittest

from api.generated_files import MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES
from api.generated_files import GenerationError, parse_generated_output


APP_CODE = "export default function App() { return <p>Hello</p>; }"


class GeneratedOutputTests(unittest.TestCase):
    def _parse(self, files: dict[str, str]):
        return parse_generated_output(json.dumps({"summary": "Small app", "files": files}))

    def test_valid_complete_file_map(self) -> None:
        files = {
            "/App.tsx": APP_CODE,
            "/components/TaskList.tsx": "export const label = 'Tasks';",
            "/styles.css": "body {color: #222;}",
            "/data/tasks.json": "[]",
        }
        generated = self._parse(files)
        self.assertEqual(generated.files, files)
        self.assertEqual(generated.notes, [])

    def test_rejects_markdown_malformed_and_duplicate_json(self) -> None:
        for raw in (
            "```json\n{}\n```",
            '{"files":',
            '{"summary":"first","summary":"second","files":{}}',
            '{"summary":"app","files":{"/App.tsx":"first","/App.tsx":"second"}}',
        ):
            with self.subTest(raw=raw), self.assertRaises(GenerationError) as raised:
                parse_generated_output(raw)
            self.assertEqual(raised.exception.code, "generation_invalid_json")

    def test_rejects_incomplete_or_invalid_file_map(self) -> None:
        for value in (
            {"summary": "app", "files": {"/styles.css": ""}},
            {"summary": "app", "files": {"/App.tsx": "   "}},
            {"summary": "app", "files": {"/App.tsx": 2}},
            {"summary": "app", "files": {"/App.tsx": APP_CODE}, "script": "ignored"},
            {"summary": "\ud800", "files": {"/App.tsx": APP_CODE}},
        ):
            with self.subTest(value=value), self.assertRaises(GenerationError) as raised:
                parse_generated_output(json.dumps(value))
            self.assertEqual(raised.exception.code, "generation_invalid_files")

    def test_rejects_unsafe_or_template_paths(self) -> None:
        for path in (
            "../extra.tsx",
            "/../extra.tsx",
            "/nested/./extra.tsx",
            "/nested//extra.tsx",
            "/%2e%2e/extra.tsx",
            "/..\\extra.tsx",
            "//host/extra.tsx",
            "/C:/extra.tsx",
            "/.env.json",
            "/scripts/install.sh",
            "/server.py",
            "/nested/package.json",
            "/PACKAGE-LOCK.JSON",
            "/node_modules/extra.tsx",
            "/index.tsx",
            "/app.tsx",
            "/AUX.tsx",
        ):
            with self.subTest(path=path), self.assertRaises(GenerationError) as raised:
                self._parse({"/App.tsx": APP_CODE, path: "unsafe-marker"})
            self.assertEqual(raised.exception.code, "generation_invalid_files")
            self.assertNotIn("unsafe-marker", raised.exception.message)

    def test_rejects_file_count_and_utf8_size_limits(self) -> None:
        many_files = {f"/file{index}.ts": "" for index in range(MAX_FILES)}
        oversized_file = "/" * (MAX_FILE_BYTES - 1) + "字"
        content = "x" * (MAX_TOTAL_BYTES // 3 + 1)
        total_files = {f"/file{index}.ts": content for index in range(3)}

        for files in (many_files, {"/large.ts": oversized_file}, total_files):
            with self.subTest(count=len(files)), self.assertRaises(GenerationError) as raised:
                self._parse({"/App.tsx": APP_CODE, **files})
            self.assertEqual(raised.exception.code, "generation_invalid_files")
