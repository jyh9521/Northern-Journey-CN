"""Shared document discovery must be portable and prune local input/output first."""
import os
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from check_docs import iter_markdown, check_tree
import check_doc_voice


class DocumentScanTests(unittest.TestCase):
    def test_case_insensitive_markdown_and_root_exclusions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'README.MD').write_text('# Notes', encoding='utf-8')
            (root / 'Guide.Md').write_text('# Guide', encoding='utf-8')
            (root / 'BUILD').mkdir()
            (root / 'BUILD/private.md').write_bytes(b'\xff')
            self.assertEqual({p.name for p in iter_markdown(root)}, {'README.MD', 'Guide.Md'})
            self.assertEqual(check_tree(root)[1], [])

    def test_excluded_directories_are_not_traversed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'README.md').write_text('# Notes', encoding='utf-8')
            for name in ['build', 'dist', 'original', '.git']:
                (root / name).mkdir()
                (root / name / 'private.md').write_bytes(b'\xff')
            visited = []
            scandir = os.scandir

            def track(path):
                visited.append(Path(path))
                return scandir(path)

            with patch('os.scandir', side_effect=track):
                self.assertEqual([p.name for p in iter_markdown(root)], ['README.md'])
            for name in ['build', 'dist', 'original', '.git']:
                self.assertNotIn(root / name, visited)

    def test_ordinary_folders_and_nested_same_names_are_not_excluded(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            for name in ['vendor-notes', 'docs/build']:
                target = root / name
                target.mkdir(parents=True)
                (target / 'guide.md').write_text('# Guide', encoding='utf-8')
            self.assertEqual({p.relative_to(root).as_posix() for p in iter_markdown(root)},
                             {'vendor-notes/guide.md', 'docs/build/guide.md'})

    def test_unreadable_document_directory_is_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'README.md').write_text('# Notes', encoding='utf-8')
            (root / 'docs').mkdir()
            scandir = os.scandir

            def deny_docs(path):
                if Path(path) == root / 'docs':
                    raise PermissionError('document directory is unreadable')
                return scandir(path)

            with patch('os.scandir', side_effect=deny_docs):
                with self.assertRaises(PermissionError):
                    iter_markdown(root)

    def test_voice_cli_fails_closed_on_directory_read_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / 'README.md').write_text('# Notes', encoding='utf-8')
            (root / 'docs').mkdir()
            scandir = os.scandir

            def deny_docs(path):
                if Path(path) == root / 'docs':
                    raise PermissionError('document directory is unreadable')
                return scandir(path)

            output = io.StringIO()
            with patch('os.scandir', side_effect=deny_docs), \
                    patch.object(sys, 'argv', ['check_doc_voice.py', str(root)]), redirect_stdout(output):
                status = check_doc_voice.main()
            self.assertEqual(status, 2, output.getvalue())
            self.assertIn('ERROR:', output.getvalue())
            self.assertNotIn('DOC_VOICE PASS', output.getvalue())


if __name__ == '__main__':
    unittest.main()
