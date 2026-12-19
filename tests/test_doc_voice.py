"""Exercise the public document-voice CLI on real Markdown fixtures."""
import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'tools/check_doc_voice.py'


class DocumentVoiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        return path

    def check(self, *args):
        return subprocess.run([sys.executable, '-X', 'utf8', str(SCRIPT),
                               str(self.root), *args], cwd=self.root,
                              capture_output=True, text=True, encoding='utf-8')

    def exceptions(self, entries):
        return self.write('assets/doc-voice-exceptions.json',
                          json.dumps({'schema': 1, 'exceptions': entries}, ensure_ascii=False))

    def exception(self, text, path='README.md', rule='VOICE001'):
        return dict(path=path, rule=rule, text=text, reason='Quoted negative example in the authoring standard.')

    def test_explicit_task_reports_fail_with_locations(self):
        cases = [
            ('根据用户要求，本项目采用独立语言目录。', 'VOICE001'),
            ('这次按用户纠正，新增对白字幕。', 'VOICE001'),
            ('已为用户完成字体替换。', 'VOICE002'),
            ('本轮为用户修复了菜单。', 'VOICE002'),
            ('## 请用户重点验收', 'VOICE003'),
            ('建议用户下一步进行实机验收。', 'VOICE003'),
            ('## 用户下一次只需验证启动', 'VOICE003'),
            ('完整包再一次性交由用户测试。', 'VOICE004'),
            ("At the user's request, we changed the font.", 'VOICE005'),
            ('We have completed the translation for the user.', 'VOICE005'),
        ]
        for text, rule in cases:
            with self.subTest(text=text):
                self.write('README.md', '# Notes\n\n' + text + '\n')
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(f'README.md:3: {rule}', result.stdout)
                self.assertIn('findings=1', result.stdout)

    def test_real_sources_permissions_and_user_actions_are_not_report_voice(self):
        text = '\n'.join([
            '用户提供的日志显示模块已加载。',
            '根据用户提供的截图，菜单仍有裁切。',
            '用户反馈序章运行正常；测试者和版本另有记录。',
            '用户更正了截图版本：实际为 v1.2。',
            '用户选择存档后，工具保留现有配置。',
            '用户要求删除个人数据时，工具先核对路径。',
            '不得覆盖用户未提交的修改；不要求用户先测试中间包。',
            '原游戏和第三方资源由用户自行提供。',
            'The user-provided dump is kept locally; the owner retains copyright.',
            'The user reported that the menu was visible; runtime acceptance remains pending.',
        ])
        self.write('README.md', text)
        self.write('TECHNICAL.md', text)
        self.write('docs/FILE_FORMATS.md', text)
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('files=3', result.stdout)
        self.assertIn('findings=0', result.stdout)

    def test_fences_inline_code_comments_and_link_targets_are_not_prose(self):
        self.write('README.md', '\n'.join([
            '````text', '```', '根据用户要求，保留示例。', '````',
            '~~~text', '已为用户完成工具。', '~~~',
            '`根据用户要求` 和 ``请用户重点验收`` 是字面示例。',
            '<!-- 根据用户要求，保留注释。', '请用户重点验收 -->',
            '[说明](https://example.test/根据用户要求)',
            '[ref]: https://example.test/请用户重点验收',
            '# 根据用户要求，修改工具。',
        ]))
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('README.md:13: VOICE001', result.stdout)
        self.assertIn('findings=1', result.stdout)

    def test_link_labels_and_blockquotes_are_still_checked(self):
        self.write('README.md', '> 根据用户要求，采用新字库。\n[请用户重点验收](guide.md)\n')
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('README.md:1: VOICE001', result.stdout)
        self.assertIn('README.md:2: VOICE003', result.stdout)

    def test_reference_definitions_do_not_shift_original_line_numbers(self):
        self.write('README.md', '# Notes\n\n\n[ref]: https://example.test\n\n根据用户要求，采用独立目录。\n')
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('README.md:6: VOICE001', result.stdout)

    def test_list_fence_cannot_hide_following_report_prose(self):
        self.write('README.md', '- ```text\n  harmless sample\n  ```\n\n根据用户要求，这是正文。\n')
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('README.md:5: VOICE001', result.stdout)
        self.assertIn('findings=1', result.stdout)

    def test_quote_and_list_code_examples_are_excluded_but_quote_prose_is_not(self):
        cases = [
            '> ```text\n> 根据用户要求，这是代码示例。\n> ```',
            '> - ~~~~text\n>   根据用户要求，这是代码示例。\n>   ~~~~',
            '1. ```text\n   根据用户要求，这是代码示例。\n   ```',
        ]
        for text in cases:
            with self.subTest(text=text):
                self.write('README.md', text + '\n\n> 根据用户要求，这是正文。\n')
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('README.md:5: VOICE001', result.stdout)
                self.assertIn('findings=1', result.stdout)

    def test_ending_a_fenced_container_does_not_hide_root_prose(self):
        for code in ['> ```text\n> 根据用户要求，这是代码示例。',
                     '- ```text\n  根据用户要求，这是代码示例。']:
            with self.subTest(code=code):
                self.write('README.md', code + '\n根据用户要求，这是正文。\n')
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('README.md:3: VOICE001', result.stdout)
                self.assertIn('findings=1', result.stdout)

    def test_quote_markers_inside_list_code_are_literal_not_new_containers(self):
        for prefix, code in [('', '> harmless sample'),
                             ('', '> 根据用户要求，这是代码示例。'),
                             ('> ', '> 根据用户要求，这是代码示例。')]:
            with self.subTest(prefix=prefix, code=code):
                self.write('README.md', f'{prefix}- ```text\n{prefix}  {code}\n{prefix}  ```\n\n根据用户要求，这是正文。\n')
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn('README.md:5: VOICE001', result.stdout)
                self.assertIn('findings=1', result.stdout)

    def test_requirements_sources_and_selected_values_are_not_task_reports(self):
        self.write('README.md', '\n'.join([
            '根据用户选择的语言加载目录。',
            '按照用户选择保存路径，不覆盖其他文件。',
            '根据用户更正的版本号核对日志。',
            '根据用户要求的字段筛选导出内容。',
        ]))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_exact_example_exception_does_not_skip_the_document(self):
        example = '| 根据用户要求，本项目采用独立语言目录。 | 翻译数据放在独立目录。 |'
        self.write('docs/FILE_FORMATS.md', example + '\n\n根据用户要求，新增工具。\n')
        self.exceptions([self.exception(example, 'docs/FILE_FORMATS.md')])
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('docs/FILE_FORMATS.md:3: VOICE001', result.stdout)
        self.assertNotIn('FILE_FORMATS.md:1:', result.stdout)
        self.assertIn('exceptions=1', result.stdout)
        self.assertIn('findings=1', result.stdout)

    def test_reviewed_source_quote_can_be_exempted_without_changing_attribution(self):
        quote = '> 原报告：“根据用户要求，记录了窗口状态。”'
        path = self.write('README.md', quote + '\n用户提供的原始日志保持不变。\n')
        entry = self.exception(quote)
        entry['reason'] = 'Verbatim attributed historical report, not the current author voice.'
        self.exceptions([entry])
        before = path.read_bytes()
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(path.read_bytes(), before)
        self.assertIn('exceptions=1', result.stdout)

    def test_exception_cannot_hide_changed_or_duplicated_lines(self):
        original = '根据用户要求，采用独立目录。'
        self.exceptions([self.exception(original)])
        for text in [original + '已为用户完成工具。', original + '\n' + original, '已采用独立目录。']:
            with self.subTest(text=text):
                self.write('README.md', text)
                result = self.check()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('EXCEPTION', result.stdout)

    def test_exception_path_and_rule_do_not_apply_elsewhere(self):
        text = '根据用户要求，采用独立目录。'
        self.write('README.md', text)
        self.write('TECHNICAL.md', text)
        self.exceptions([self.exception(text)])
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn('TECHNICAL.md:1: VOICE001', result.stdout)

    def test_invalid_exception_entries_fail_closed(self):
        text = '根据用户要求，采用独立目录。'
        self.write('README.md', text)
        for field, value in [('path', '*.md'), ('path', '../README.md'),
                             ('path', '/README.md'), ('path', 'docs\\a.md'),
                             ('path', 'missing.md'), ('rule', 'UNKNOWN'),
                             ('reason', ''), ('text', ''), ('text', text + '\n')]:
            with self.subTest(field=field, value=value):
                entry = self.exception(text)
                entry[field] = value
                self.exceptions([entry])
                result = self.check()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('EXCEPTION', result.stdout)

    def test_duplicate_and_malformed_exception_config_fails_closed(self):
        text = '根据用户要求，采用独立目录。'
        self.write('README.md', text)
        values = ['not json', '{"schema":1,"schema":1,"exceptions":[]}',
                  json.dumps({'schema': 99, 'exceptions': []}),
                  json.dumps({'schema': 1, 'exceptons': []}),
                  json.dumps({'schema': 1, 'exceptions': [self.exception(text)] * 2})]
        for value in values:
            with self.subTest(value=value):
                self.write('assets/doc-voice-exceptions.json', value)
                result = self.check()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('EXCEPTION', result.stdout)

    def test_scan_reuses_document_scope_and_case_handling(self):
        self.write('README.MD', '已采用独立目录。')
        self.write('docs/build/guide.Md', '根据用户要求，采用独立目录。')
        for name in ['build', 'DIST', 'ORIGINAL', 'node_modules']:
            path = self.write(name + '/private.md', 'ignored')
            path.write_bytes(b'\xff')
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('files=2', result.stdout)
        self.assertIn('docs/build/guide.Md:1: VOICE001', result.stdout)

    def test_invalid_document_and_root_are_errors_not_green(self):
        path = self.write('README.md', 'text')
        path.write_bytes(b'\xff')
        result = self.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ERROR', result.stdout)
        for target in [self.root / 'absent', path]:
            result = subprocess.run([sys.executable, str(SCRIPT), str(target)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn('ERROR', result.stdout)

    def test_empty_root_and_missing_explicit_config_are_errors(self):
        result = self.check()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ERROR', result.stdout)
        self.write('README.md', '# Notes')
        result = self.check('--exceptions', str(self.root / 'missing.json'))
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('EXCEPTION', result.stdout)

    def test_copied_tools_work_in_a_new_project_without_baseline_documents(self):
        project = self.root / 'Example Localization 文档'
        tools = project / 'tools'
        tools.mkdir(parents=True)
        self.assertTrue(SCRIPT.is_file(), 'the portable checker is missing')
        for name in ['check_doc_voice.py', 'check_docs.py']:
            shutil.copyfile(ROOT / 'tools' / name, tools / name)
        (project / 'README.md').write_text('用户提供的日志仍待复核。\n', encoding='utf-8')
        result = subprocess.run([sys.executable, '-X', 'utf8', str(tools / 'check_doc_voice.py')],
                                cwd=self.root, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('files=1; findings=0; exceptions=0; errors=0', result.stdout)
        (project / 'README.md').write_text('根据用户要求，新增工具。\n', encoding='utf-8')
        result = subprocess.run([sys.executable, '-X', 'utf8', str(tools / 'check_doc_voice.py')],
                                cwd=self.root, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('README.md:1: VOICE001', result.stdout)


if __name__ == '__main__':
    unittest.main()
