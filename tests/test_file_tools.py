import unittest

from pydantic import TypeAdapter, ValidationError

from api.file_tools import FileOperation, FileToolError, apply_file_operations, list_files, read_file

OPERATIONS = TypeAdapter(list[FileOperation])


class FileToolTests(unittest.TestCase):
    def test_execute_operations_against_a_copy(self) -> None:
        before = {"/App.tsx": "old", "/components/Item.tsx": "item", "/styles.css": "old CSS"}
        operations = OPERATIONS.validate_python([
            {"tool": "update_file", "path": "/App.tsx", "content": "new"},
            {"tool": "rename_file", "path": "/components/Item.tsx", "new_path": "/views/List.tsx"},
            {"tool": "delete_file", "path": "/styles.css"},
            {"tool": "create_file", "path": "/data.json", "content": "{}"},
        ])
        after = apply_file_operations(before, operations)
        self.assertEqual(list_files(after), ["/App.tsx", "/data.json", "/views/List.tsx"])
        self.assertEqual(read_file(after, "/views/List.tsx"), "item")
        self.assertEqual(read_file(before, "/App.tsx"), "old")
        self.assertIn("/styles.css", before)

    def test_reject_invalid_paths_and_conflicts(self) -> None:
        for invalid in ("/../secret.ts", "/node_modules/w.ts", "/app/package.json", "/index.tsx", "/command.sh"):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                OPERATIONS.validate_python([{"tool": "create_file", "path": invalid, "content": ""}])
        before = {"/App.tsx": "app", "/components.ts": "component"}
        for conflict in ("/app.tsx", "/components.ts/Item.tsx"):
            with self.subTest(conflict=conflict), self.assertRaises(FileToolError):
                apply_file_operations(before, OPERATIONS.validate_python([
                    {"tool": "create_file", "path": conflict, "content": ""},
                ]))
        with self.assertRaises(FileToolError):
            apply_file_operations(before, OPERATIONS.validate_python([{"tool": "delete_file", "path": "/App.tsx"}]))
        self.assertEqual(read_file(before, "/App.tsx"), "app")
