import json
import tomllib

from test_switcher import CodexHomeFixture


class ModelCatalogTests(CodexHomeFixture):
    def cache(self, rows):
        (self.home/'models_cache.json').write_text(json.dumps({'models': rows}))

    def test_persistent_is_model_specific_and_round_trips(self):
        self.cache([
            {'slug': 'gpt-6.3-astra', 'supported_reasoning_levels': [
                {'effort': 'high'}, {'effort': 'persistent'}]},
            {'slug': 'gpt-6.2-sol', 'supported_reasoning_levels': [{'effort': 'high'}]},
        ])
        with self.assertRaises(ValueError):
            self.app.switch('openai', 'gpt-6.2-sol', 'persistent')
        self.assertEqual(self.app.store.list(), [])
        preview = self.app.preview_switch('openai', 'gpt-6.3-astra', 'persistent')
        self.assertEqual(preview['effort'], 'persistent')
        self.app.switch('openai', 'gpt-6.2-sol', 'high')
        original = self.app.routes()
        result = self.app.switch('openai', 'gpt-6.3-astra', 'persistent')
        self.assertEqual(tomllib.loads(self.app.config.read_text())['model_reasoning_effort'], 'persistent')
        self.assertEqual({r['reasoning_effort'] for r in self.app.routes()}, {'persistent'})
        self.app.restore(result['backup_id'])
        self.assertEqual(self.app.routes(), original)

    def test_future_models_and_efforts_follow_catalog_changes(self):
        self.cache([{'slug': 'o-next', 'visibility': 'list', 'supported_reasoning_levels': [
            {'effort': 'adaptive_v2'}, {'effort': 'deep-mode'}, {'effort': 'adaptive_v2'},
            {'effort': []}, {'effort': 'bad\nvalue'}, None]},
            {'slug': 'deepseek-flash'}, {'slug': 'bad name'}, {'slug': 'hidden', 'visibility': 'hide'}])
        self.assertEqual(self.app.model_options()['openai'], [
            {'slug': 'o-next', 'efforts': ['adaptive_v2', 'deep-mode']}])
        self.app.preview_switch('openai', 'o-next', 'adaptive_v2', migrate=False)
        self.cache([{'slug': 'o-next', 'default_reasoning_level': 'balanced'}])
        with self.assertRaises(ValueError):
            self.app.switch('openai', 'o-next', 'adaptive_v2', migrate=False)
        self.assertEqual(self.app.store.list(), [])
        self.app.switch('openai', 'o-next', 'balanced', migrate=False)
        self.assertEqual(self.app.runtime_status()['effort'], 'balanced')

    def test_deepseek_catalog_can_replace_old_models(self):
        (self.home/'models.json').write_text(json.dumps({'models': [
            {'slug': 'deepseek-next', 'supported_reasoning_levels': [{'effort': 'adaptive'}]},
            {'slug': 'deepseek-flash', 'visibility': 'hide'}, {'slug': 'gpt-6.3-astra'}]}))
        self.assertEqual(self.app.model_options()['deepseek'], [
            {'slug': 'deepseek-next', 'efforts': ['adaptive']}])
        self.app.switch('deepseek', 'deepseek-next', 'adaptive', migrate=False)
        self.assertEqual(self.app.runtime_status()['model'], 'deepseek-next')
        self.app.repair_deepseek()

    def test_gpt_choices_follow_visible_cache_order_without_stale_defaults(self):
        self.cache([
            {'slug': 'gpt-6.2-sol', 'visibility': 'list',
             'supported_reasoning_levels': [{'effort': 'high'}, {'effort': 'ultra'}]},
            {'slug': 'gpt-reserve', 'visibility': 'hide'},
            {'slug': 'gpt-6.1-sol', 'visibility': 'hide'},
            {'slug': 'gpt-6.2-astra', 'visibility': 'list'},
            {'slug': 'codex-auto-review', 'visibility': 'hide'},
            {'slug': 'gpt-6.2-sol', 'visibility': 'list'},
        ])
        options = self.app.model_options()['openai']
        self.assertEqual([m['slug'] for m in options], ['gpt-6.2-sol', 'gpt-6.2-astra'])
        self.assertEqual(options[0]['efforts'], ['high', 'ultra'])

    def test_hidden_model_cannot_be_selected(self):
        self.cache([{'slug': 'gpt-6.2-sol', 'visibility': 'list'},
                    {'slug': 'gpt-reserve', 'visibility': 'hide'}])
        with self.assertRaises(ValueError):
            self.app.switch('openai', 'gpt-reserve', migrate=False)
        self.assertEqual(self.app.store.list(), [])

    def test_all_hidden_cache_does_not_restore_hidden_fallbacks(self):
        self.cache([{'slug': 'gpt-6.1-sol', 'visibility': 'hide'}])
        self.assertEqual(self.app.model_options()['openai'], [])

    def test_missing_or_corrupt_cache_prefers_62_sol(self):
        for content in [None, '{broken']:
            if content is not None:
                (self.home/'models_cache.json').write_text(content)
            options = self.app.model_options()['openai']
            self.assertEqual(options[0]['slug'], 'gpt-6.2-sol')

    def test_62_default_switch_preserves_history(self):
        self.cache([{'slug': 'gpt-6.2-sol', 'visibility': 'list',
                     'supported_reasoning_levels': [{'effort': 'high'}]}])
        routes = self.app.routes()
        before = (self.home/'sessions/one.jsonl').read_bytes()
        self.app.switch('openai', 'gpt-6.2-sol', migrate=False)
        self.assertEqual(self.app.runtime_status()['model'], 'gpt-6.2-sol')
        self.assertEqual(self.app.routes(), routes)
        self.assertEqual((self.home/'sessions/one.jsonl').read_bytes(), before)
