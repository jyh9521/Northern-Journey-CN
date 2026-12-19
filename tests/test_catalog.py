import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from validate_catalog import read_catalog, source_digest, validate_catalog
from locale_policies.zh_sentence_endings import full_stop_positions


def catalog():
    source = 'Save complete.'
    fingerprint = source_digest(source)
    return {
        'schema_version': 1, 'locale': 'zh-CN', 'source_revision': 'synthetic-v1',
        'strings': [{
            'id': 'ui:001', 'resource': 'synthetic/ui', 'context': 'save toast',
            'text_role': 'other', 'source': source, 'source_sha256': fingerprint,
            'target': '保存成功', 'disposition': 'translated', 'review': 'reviewed',
            'review_source_sha256': fingerprint, 'reason': '',
        }],
    }


class CatalogTests(unittest.TestCase):
    def test_example_release_data(self):
        self.assertEqual(validate_catalog(read_catalog(ROOT / 'examples/catalog.json'), release=True), [])

    def test_valid_catalog(self):
        self.assertEqual(validate_catalog(catalog(), release=True), [])

    def test_duplicate_ids(self):
        data = catalog()
        data['strings'].append(copy.deepcopy(data['strings'][0]))
        self.assertIn('duplicate ID', '\n'.join(validate_catalog(data)))

    def test_source_change_invalidates_review(self):
        data = catalog()
        entry = data['strings'][0]
        entry['source'] = 'New source'
        entry['source_sha256'] = source_digest(entry['source'])
        self.assertIn('stale or missing', '\n'.join(validate_catalog(data, release=True)))

    def test_untranslated_draft(self):
        data = catalog()
        data['strings'][0].update(target=None, disposition='untranslated', review='draft', review_source_sha256=None)
        self.assertEqual(validate_catalog(data), [])
        self.assertTrue(validate_catalog(data, release=True))

    def test_intentional_empty(self):
        data = catalog()
        data['strings'][0].update(target='', disposition='intentional_empty', reason='Verified hidden label')
        self.assertEqual(validate_catalog(data, release=True), [])

    def test_keep_source(self):
        data = catalog()
        entry = data['strings'][0]
        entry.update(target=entry['source'], disposition='keep_source', reason='Verbatim narrative quotation', text_role='story')
        self.assertEqual(validate_catalog(data, release=True), [])

    def test_english_locale_not_subject_to_chinese_style(self):
        data = catalog()
        data.update(locale='en-US')
        data['strings'][0]['target'] = 'Save complete.'
        self.assertEqual(validate_catalog(data, release=True), [])

    def test_chinese_variants_explicitly_enabled(self):
        for locale in ('zh', 'zh-CN', 'zh-TW', 'zh-Hans', 'zh-Hant', 'zh-cn', 'zh-HK', 'zh-Hans-CN'):
            with self.subTest(locale=locale):
                data = catalog()
                data['locale'] = locale
                data['strings'][0]['target'] = '保存成功。'
                self.assertIn('zh_sentence_ending', '\n'.join(validate_catalog(data)))

    def test_story_and_dialogue_exempt(self):
        for role in ('story', 'dialogue'):
            data = catalog()
            data['strings'][0].update(text_role=role, target='夜色渐深。')
            self.assertEqual(validate_catalog(data, release=True), [])

    def test_unknown_role_needs_release_review(self):
        data = catalog()
        data['strings'][0]['text_role'] = 'unknown'
        self.assertEqual(validate_catalog(data), [])
        self.assertTrue(validate_catalog(data, release=True))

    def test_duplicate_json_key_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'duplicate.json'
            path.write_text('{"locale":"zh-CN","locale":"en-US"}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
                read_catalog(path)

    def test_nonstandard_nan_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'nan.json'
            path.write_text('{"schema_version":NaN}', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'non-JSON'):
                read_catalog(path)

    def test_cli_success_and_no_write(self):
        path = ROOT / 'examples/catalog.json'
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        result = subprocess.run([sys.executable, str(ROOT / 'tools/validate_catalog.py'), str(path), '--release'], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn('mode=release-data', result.stdout)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), before)

    def test_cli_invalid_data_exit_one(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'bad.json'
            data = catalog()
            data['strings'][0]['target'] = '保存成功。'
            path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            result = subprocess.run([sys.executable, str(ROOT / 'tools/validate_catalog.py'), str(path)], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 1)
            self.assertIn('zh_sentence_ending', result.stdout)

    def test_cli_missing_input_exit_two(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run([sys.executable, str(ROOT / 'tools/validate_catalog.py'), str(Path(directory) / 'missing.json')], capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(result.returncode, 2)
            self.assertIn('ERROR:', result.stderr)


INVALID_ENTRIES = {
    'numeric_id': {'id': 1},
    'blank_id': {'id': ' '},
    'blank_resource': {'resource': ''},
    'bad_role': {'text_role': 'subtitle'},
    'bad_disposition': {'disposition': 'done'},
    'bad_review': {'review': 'final'},
    'bad_source_hash': {'source_sha256': '0' * 64},
    'stale_review_hash': {'review_source_sha256': '0' * 64},
    'missing_review_hash': {'review_source_sha256': None},
    'malformed_review_hash': {'review_source_sha256': 'no'},
    'empty_translation': {'target': ''},
    'whitespace_translation': {'target': '  '},
    'null_translation': {'target': None},
    'numeric_target': {'target': 3},
    'untranslated_nonnull': {'disposition': 'untranslated', 'review': 'draft'},
    'untranslated_approved': {'disposition': 'untranslated', 'target': None},
    'empty_without_reason': {'disposition': 'intentional_empty', 'target': ''},
    'empty_with_text': {'disposition': 'intentional_empty', 'reason': 'why'},
    'keep_wrong_text': {'disposition': 'keep_source', 'reason': 'why'},
    'source_surrogate': {'source': '\ud800'},
    'target_surrogate': {'target': '\udfff'},
}


def entry_test(changes):
    def test(self):
        data = catalog()
        data['strings'][0].update(changes)
        self.assertTrue(validate_catalog(data), changes)
    return test


for name, changes in INVALID_ENTRIES.items():
    setattr(CatalogTests, f'test_reject_{name}', entry_test(changes))


INVALID_ROOTS = {
    'bool_schema': {'schema_version': True},
    'unsupported_schema': {'schema_version': 2},
    'bad_locale': {'locale': []},
    'blank_revision': {'source_revision': ''},
    'nonarray_entries': {'strings': {}},
    'nonobject_entry': {'strings': [None]},
}


def root_test(changes):
    def test(self):
        data = catalog()
        data.update(changes)
        self.assertTrue(validate_catalog(data), changes)
    return test


for name, changes in INVALID_ROOTS.items():
    setattr(CatalogTests, f'test_reject_{name}', root_test(changes))


class PunctuationTests(unittest.TestCase):
    pass


PUNCTUATION_CASES = {
    'simple': ('保存成功。', 1),
    'clean': ('保存成功', 0),
    'comma': ('保存完成，请继续。', 0),
    'ascii_comma': ('保存完成,请继续。', 0),
    'enumeration_comma': ('获得药草、铁矿石。', 0),
    'semicolon': ('提高攻击力；持续十秒。', 1),
    'colon': ('结果：成功。', 1),
    'two_sentences': ('保存完成，请继续。按键返回。', 1),
    'two_without_commas': ('保存成功。按键返回。', 2),
    'quote': ('「保存成功。」', 1),
    'curly_quote': ('“保存成功。”', 1),
    'bracket': ('（保存成功。）', 1),
    'question': ('是否覆盖？', 0),
    'exclamation': ('保存失败！', 0),
    'chinese_ellipsis': ('正在加载……', 0),
    'ascii_ellipsis': ('正在加载...', 0),
    'ellipsis_continuation': ('保存完成，请稍候……然后继续。', 0),
    'question_boundary': ('保存完成，要继续吗？按键返回。', 1),
    'soft_line_wrap': ('保存完成，\n请继续。', 0),
    'soft_crlf_wrap': ('保存完成，\r\n请继续。', 0),
    'version': ('版本 1.2.3', 0),
    'decimal': ('倍率 1.5', 0),
    'filename': ('打开 config.ini', 0),
    'numeric_dot_review': ('数值为 3.', 0),
    'ascii_terminal': ('保存成功.', 1),
    'ascii_quote': ('「保存成功.」', 1),
    'ascii_word_dots_need_review': ('Done. Next.', 0),
    'ascii_comma_terminal': ('完成,继续.', 0),
    'emoji': ('保存成功✅。', 1),
}


def punctuation_test(text, count):
    def test(self):
        self.assertEqual(len(list(full_stop_positions(text))), count, text)
    return test


for name, (text, count) in PUNCTUATION_CASES.items():
    setattr(PunctuationTests, f'test_{name}', punctuation_test(text, count))


if __name__ == '__main__':
    unittest.main()
