import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import CascadeurTools as ct
from CascadeurTools import _core, API, Bridge


class CoreTests(unittest.TestCase):
    @unittest.skipUnless(__import__('sys').platform=='win32','Windows counters')
    def test_memory_sampling_reuses_ffi_types(self):
        from CascadeurTools import Scene
        counters = Scene._memory_api()[0]
        before = Scene._memory_api.cache_info().hits
        for _ in range(32):
            self.assertGreater(Scene._process_memory()['private_mib'],0)
        self.assertEqual(Scene._memory_api.cache_info().hits-before,32)
        self.assertIs(Scene._memory_api()[0],counters)

    def test_memory_guard_is_read_only_until_pressure_and_opt_in(self):
        import sys
        from CascadeurTools import Scene, InteractiveIK
        low = dict(resident_mib=500,private_mib=9000)
        high = dict(resident_mib=4464,private_mib=9000)
        with patch.object(sys,'platform','win32'), patch.object(_core,'app'), \
                patch.object(Scene,'_memory_idle') as idle, patch('gc.collect') as gc, \
                patch.object(InteractiveIK,'_prepare_ui'), patch.object(Scene,'_compact_heaps'), \
                patch.object(Scene,'_process_memory',side_effect=[low,high,high,high,low]) as read:
            self.assertTrue(Scene.memory_guard(apply=True)['ready'])
            self.assertFalse(Scene.memory_guard()['ready'])
            idle.assert_not_called()
            gc.assert_not_called()
            result = Scene.memory_guard(apply=True)
            self.assertEqual(result['actions'],['python_gc','qml_gc','compact_heaps','trim'])
            self.assertEqual(result['after'],low)
            self.assertTrue(result['ready'])
            read.assert_called_with(trim=True)
            gc.assert_called_once_with(2)

    def test_memory_guard_checks_busy_and_refuses_load_if_still_high(self):
        import sys
        from CascadeurTools import Scene, InteractiveIK
        high = dict(resident_mib=5000,private_mib=7000)
        with patch.object(sys,'platform','win32'), patch.object(_core,'app') as app, \
                patch.object(Scene,'_process_memory',return_value=high), \
                patch.object(InteractiveIK,'_prepare_ui'), patch.object(Scene,'_compact_heaps'), patch('gc.collect') as gc:
            with patch.object(Scene,'_pending_imports',[object()]):
                with self.assertRaisesRegex(_core.CascadeurError,'idle'):
                    Scene._before_load()
            gc.assert_not_called()
            with patch.object(Scene,'_memory_idle'), patch('pathlib.Path.is_file',return_value=True):
                with self.assertRaisesRegex(_core.CascadeurError,'headroom'):
                    Scene.open_file('test.casc')
            app.return_value.get_data_source_manager.assert_not_called()

    def test_private_budget_after_trim_and_deferred_compaction(self):
        import sys
        from CascadeurTools import Scene, InteractiveIK
        high = dict(resident_mib=500,private_mib=10752)
        low = dict(resident_mib=500,private_mib=6500)
        with patch.object(sys,'platform','win32'), patch.object(_core,'app'), \
                patch.object(Scene,'_closed_since_load',False), patch.object(Scene,'_memory_idle'), \
                patch.object(InteractiveIK,'_prepare_ui'), patch('gc.collect'), \
                patch.object(Scene,'_compact_heaps') as heaps, \
                patch.object(Scene,'_process_memory',side_effect=[high,high,high,low,low,low,low]):
            self.assertFalse(Scene.memory_guard(compact=True)['ready'])
            heaps.assert_not_called()
            with self.assertRaisesRegex(_core.CascadeurError,'headroom'):
                Scene._before_load()
            Scene._closed_since_load = True
            self.assertEqual(Scene._before_load()['actions'],['python_gc','qml_gc','compact_heaps'])
            self.assertFalse(Scene._before_load()['applied'])
            self.assertEqual(heaps.call_count,2)

    def test_menu_collection_requires_explicit_idle_opt_in(self):
        import sys
        from CascadeurTools import Scene, InteractiveIK
        low = dict(resident_mib=500,private_mib=7600)
        with patch.object(sys,'platform','win32'), patch.object(_core,'app'), \
                patch.object(Scene,'_process_memory',return_value=low), \
                patch.object(Scene,'_memory_idle') as idle, patch('gc.collect'), \
                patch.object(InteractiveIK,'_prepare_ui'), patch.object(Scene,'_compact_heaps') as compact, \
                patch.object(Scene,'_retired_menus',side_effect=[dict(detached=0),dict(detached=7)]) as menus:
            Scene.memory_guard(apply=True)
            menus.assert_not_called()
            self.assertFalse(Scene.memory_guard(menus=True)['applied'])
            menus.assert_called_once_with(False)
            compact.assert_not_called()
            report = Scene.memory_guard(menus=True,apply=True)
            self.assertEqual(report['menus']['detached'],7)
            self.assertEqual(report['actions'][0],'detach_menus')
            menus.assert_called_with(True)
            idle.side_effect = _core.CascadeurError('busy')
            with self.assertRaisesRegex(_core.CascadeurError,'busy'):
                Scene.memory_guard(menus=True,apply=True)
            self.assertEqual(menus.call_count,2)

    def test_memory_guard_validation_and_unsupported_platform(self):
        import sys
        from CascadeurTools import Scene
        for args in (dict(apply=1),dict(limit_mib=1),dict(reserve_mib=True),
                     dict(limit_mib=2.5),dict(reserve_mib=0),dict(private_limit_mib=1536),
                     dict(compact=1),dict(menus=1)):
            with self.assertRaises(ValueError):
                Scene.memory_guard(**args)
        with patch.object(sys,'platform','linux'),patch.object(Scene,'_process_memory') as read:
            self.assertIsNone(Scene._before_load()['ready'])
            read.assert_not_called()

    def test_checkout_and_editor_paths_are_independent(self):
        from pathlib import Path
        import os
        import sys
        checkout = Path(__file__).resolve().parents[2]
        editor = checkout/'separate editor'
        with patch.dict(os.environ, CASCADEUR_HOME=str(editor)):
            self.assertEqual(_core.install_root(), editor)
            self.assertIn(checkout.as_posix(), Bridge.script({'op': 'Scene.info'}))
            self.assertNotIn(editor.as_posix(), Bridge.script({'op': 'Scene.info'}))
            with patch.object(sys,'executable',str(checkout/'host'/'cascadeur.exe')):
                self.assertEqual(_core.install_root(),checkout/'host')

    def test_warm_bridge_request_preserves_import_caches(self):
        import importlib
        import sys
        with patch.object(importlib,'invalidate_caches',side_effect=AssertionError('global invalidation')), \
                patch.object(ct,'execute',return_value='ok'),patch.object(sys,'path',list(sys.path)):
            for _ in range(3):
                self.assertEqual(eval(Bridge.script({'op':'Scene.current'},root='/warm/library')),'ok')
            self.assertEqual(sys.path.count('/warm/library'),1)

    def test_bridge_declines_redirect(self):
        from urllib.request import Request
        request = Request("http://127.0.0.1:8765/mcp", data=b"{}")
        for code in (301,302,303,307,308):
            self.assertIsNone(Bridge._NoRedirect().redirect_request(
                request,None,code,"",{},"https://example.org/"))

    def test_host_swallowed_exception_is_not_success(self):
        def modify(label, callback):
            try:
                callback(None, None, None)
            except Exception:
                pass
            return True
        ds = SimpleNamespace(model_viewer=lambda: None, modify=modify, modify_update=modify)
        def bad(*args):
            raise ValueError('inside callback')
        with self.assertRaisesRegex(_core.ModifyError, 'inside callback'):
            _core.edit('test', bad, ds)

    def test_false_return_is_failure(self):
        def modify(label, callback):
            callback(None, None, None)
            return False
        ds = SimpleNamespace(model_viewer=lambda: None, modify=modify, modify_update=modify)
        with self.assertRaises(_core.ModifyError):
            _core.edit('test', lambda *a: 12, ds)

    def test_edit_return_value(self):
        def modify(label, callback):
            callback(1, 2, 3, 4)
            return True
        ds = SimpleNamespace(model_viewer=lambda: None, modify=modify, modify_update_with_session=modify)
        self.assertEqual(_core.edit('test', lambda *a: list(a), ds, session=True), [1, 2, 3, 4])

    def test_quaternion_is_json(self):
        q = SimpleNamespace(w=lambda: 1., x=lambda: 0., y=lambda: 0., z=lambda: 0.)
        self.assertEqual(json.loads(json.dumps(_core.jsonable(q))), {'w': 1., 'x': 0., 'y': 0., 'z': 0.})

    def test_batch_validates_all_signatures_before_writes(self):
        calls = []
        def fake(required):
            calls.append(required)
        with patch.object(ct, '_function', return_value=fake):
            with self.assertRaises(TypeError):
                ct.batch([{'op': 'x', 'args': {'required': 1}}, {'op': 'x', 'args': {'typo': 2}}])
        self.assertEqual(calls, [])

    def test_batch_reports_partial_completion(self):
        def fake(value):
            if value == 2:
                raise ValueError('failure')
            return value
        with patch.object(ct, '_function', return_value=fake):
            result = ct.batch([{'op':'x','args':{'value':n}} for n in (1,2,3)])
        self.assertFalse(result['ok'])
        self.assertEqual(result['completed'], 2)
        self.assertEqual(result['results'][0]['result'], 1)

    def test_dispatch_rejects_private_or_imported(self):
        for name in ['_core.action', 'API.importlib', 'API._target', 'Scene.current.extra']:
            with self.assertRaises(ValueError):
                ct.call(name)

    def test_script_quotes_arguments_without_injection(self):
        script = Bridge.script({'op':'Scene.objects','args':{'name':"'\n__import__('bad')"}}, root='E:\\中文\\Cascadeur')
        compile(script, '<test>', 'eval')
        self.assertIn('E:/中文/Cascadeur', script)

    def test_bridge_mcp_errors_and_error_logs(self):
        with patch.object(Bridge, '_request', return_value={'error': {'message':'bad'}}):
            with self.assertRaises(Bridge.BridgeError):
                Bridge.run_script('1')
        with patch.object(Bridge, 'run_script', return_value={'ok':True,'value':'1','messages':[{'level':'Error','text':'failed'}]}):
            with self.assertRaisesRegex(Bridge.BridgeError, 'failed'):
                Bridge.run({'op':'Scene.current'})

    def test_bridge_decodes_result_without_eval(self):
        with patch.object(Bridge, 'run_script', return_value={'ok':True,'value':"__import__('os').getcwd()"}):
            with self.assertRaises(Bridge.BridgeError):
                Bridge.run({'op':'Scene.current'})

    def test_bridge_localhost_only(self):
        for url in ['http://example.com', 'https://127.0.0.1', 'http://user@localhost']:
            with self.assertRaises(ValueError):
                Bridge._url(url, '/mcp')
        self.assertEqual(Bridge._url('http://127.0.0.1:8765/mcp','/mcp'), 'http://127.0.0.1:8765/mcp')

    def test_api_pipeline_keeps_native_references(self):
        obj = SimpleNamespace(make=lambda: [1,2,3])
        with patch.object(_core, 'app', return_value=obj):
            self.assertEqual(API.pipeline([{'target':'app','call':'make','as':'a'},
                                           {'target':'a','call':'count','args':[2]}]), [[1,2,3],1])

    def test_index_covers_installed_stubs(self):
        data = API.stub_index(limit=1)
        self.assertGreater(data['total'], 1000)
        self.assertEqual(len(data['items']), 1)
        self.assertGreater(API.actions('Scene.Undo')['total'], 0)


if __name__ == '__main__':
    unittest.main()
