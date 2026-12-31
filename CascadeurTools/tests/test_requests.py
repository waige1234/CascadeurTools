"""Offline request, CLI and data-volume regression tests."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import CascadeurTools as ct
from CascadeurTools import Bridge, Keyframe, __main__ as cli, _core


SAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def command(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err), patch.object(sys, 'argv', ['ct', *args]):
        code = cli.main()
    return code, out.getvalue(), err.getvalue()


class TestRequests(unittest.TestCase):
    def test_ambiguous_requests_never_execute(self):
        step = {'op': 'Scene.info'}
        invalid = [None, {}, [], {'op': 'Scene.info', 'arg': {}},
                   dict(step, stop_on_error=True), dict(step, batch=[step]),
                   dict(batch=[step], args={}), dict(batch=[step], stop_on_eror=False),
                   dict(batch=[step, {}]), dict(batch=[step, dict(step, args=None)])]
        invalid += [dict(batch=value) for value in (None, 3, {}, [], '')]
        invalid += [dict(batch=[step], stop_on_error=x) for x in (None, 0, 1, 'false')]
        calls = []
        with patch.object(ct, '_function', return_value=lambda: calls.append(1)):
            for request in invalid:
                with self.subTest(request=request), self.assertRaises(ValueError):
                    ct.execute(request)
            with self.assertRaises(ValueError):
                ct.batch([step], stop_on_error=None)
        self.assertEqual(calls, [])

    def test_nested_checks_precede_writes(self):
        first = dict(op='Timeline.set_frame', args={'frame': 1})
        job = dict(op='Jobs.submit', args=dict(**first, checks=[dict(op='Scene.info', changed=False)]))
        nested = dict(op='Workflow.run', args=dict(steps=[dict(id='bad', **job)]))
        with patch.object(_core, 'domain_scene') as domain:
            for item in (job, nested):
                with self.assertRaisesRegex(ValueError, r'batch\[1\]'):
                    ct.batch([first, item], stop_on_error=False)
            domain.assert_not_called()

    def test_explicit_continue_and_default_stop(self):
        calls = []

        def record(v):
            calls.append(v)
            if v == 1:
                raise ValueError('first')
            return v

        steps = [dict(op='fake', args=dict(v=v)) for v in (1, 2)]
        with patch.object(ct, '_function', return_value=record):
            self.assertEqual(ct.execute({'batch': steps})['completed'], 1)
            result = ct.execute({'batch': steps, 'stop_on_error': False})
        self.assertEqual(calls, [1, 1, 2])
        self.assertFalse(result['ok'])
        self.assertEqual(result['results'][1]['result'], 2)

    def test_json_and_bridge_reject_dangerous_ambiguity_before_send(self):
        cases = ['{"op":"Scene.info","op":"Scene.current"}',
                 '{"op":"Timeline.set_frame","args":{"frame":1,"frame":2}}']
        cases += ['{"op":"Timeline.set_frame","args":{"frame":' + v + '}}'
                  for v in ('NaN', '1e999', '-Infinity')]
        with patch.object(Bridge, '_request') as send:
            for text in cases:
                for method in (ct.validate, ct.execute, Bridge.run):
                    with self.subTest(text=text, method=method), self.assertRaises(ValueError):
                        method(text)
            with self.assertRaisesRegex(TypeError, r'batch\[1\]'):
                Bridge.run({'batch': [dict(op='Scene.info'), dict(op='Timeline.set_frame')]})
            send.assert_not_called()

    def test_readonly_script_roundtrip(self):
        with patch.object(sys, 'path', list(sys.path)), patch.object(_core, 'domain_scene') as get_scene:
            get_scene.return_value.get_current_frame.return_value = 0
            source = Bridge.script('{"op":"Timeline.current_frame"}')
            get_scene.assert_not_called()
            self.assertEqual(eval(source), 0)
            get_scene.assert_called_once()

    def test_cli_dry_run(self):
        with patch.object(Bridge, '_request') as send, patch.object(_core, 'view_scene') as view:
            for sample in SAMPLES.glob('*.json'):
                code, out, err = command('--validate', '--request', str(sample), '--compact')
                self.assertEqual(code, 0, (sample, err))
                self.assertTrue(json.loads(out)['operations'])
            code, out, err = command('Timeline.set_frame', '--args', '{"frame":0}', '--validate')
            self.assertEqual(code, 0, err)
            self.assertFalse(json.loads(out)['batch'])
            send.assert_not_called()
            view.assert_not_called()

    def test_cli_rejects_conflicts_offline(self):
        path = str(SAMPLES / 'inspect.json')
        with patch.object(Bridge, '_request') as send:
            for args in [('--request', path, '--args', '{}'), ('Scene.info', '--request', path),
                         ('health', '--validate'), ('--script',), ('Scene.info', '--names-only'),
                         ('Scene.info', '--query', 'oops'), ('health', '--timeout', 'nan'),
                         ('Scene.info', '--timeout', '0'),
                         ('Timeline.set_frame', '--args', '{"frame":1,"frame":2}')]:
                code, out, err = command(*args)
                self.assertEqual((code, out), (1, ''), args)
                self.assertFalse(json.loads(err)['ok'])
            send.assert_not_called()

    def test_cli_timeouts(self):
        with patch.object(Bridge, '_request', return_value={'ok': True}) as send:
            for flags, expected in [((), 5), (('--timeout', '1.25'), 1.25)]:
                self.assertEqual(command('health', *flags)[0], 0)
                self.assertEqual(send.call_args.kwargs['timeout'], expected)
        with patch.object(Bridge, 'run', return_value=True) as run:
            for flags, expected in [((), 35), (('--timeout', '2.5'), 2.5)]:
                self.assertEqual(command('Scene.info', *flags)[0], 0)
                self.assertEqual(run.call_args.args[2], expected)

    def test_catalog_only_removes_metadata(self):
        expected = [r['op'] for r in ct.catalog('Keyframe', query='key')]
        self.assertTrue(expected)
        code, out, err = command('catalog', '--module', 'Keyframe', '--query', 'key',
                                 '--names-only', '--compact')
        self.assertEqual(code, 0, err)
        self.assertEqual(out, json.dumps(expected, separators=(',', ':')) + '\n')
        with self.assertRaises(ValueError):
            ct.catalog('Keyframe', details=True, names_only=True)


class TestSummary(unittest.TestCase):
    @staticmethod
    def query(layers, **args):
        def layer(i):
            return SimpleNamespace(header=SimpleNamespace(name='Track ' + str(i)),
                                   key_frame_indices=lambda: iter(layers[i]))

        viewer = SimpleNamespace(all_layer_ids=lambda: range(len(layers)), layer=layer)
        scene = SimpleNamespace(layers_viewer=lambda: viewer)
        with patch.object(_core, 'domain_scene', return_value=scene):
            return Keyframe.list_keys(**args)

    def test_ranges_unsorted_and_empty(self):
        tracks = [[4, 0, 6, 2], [], [5]]
        self.assertEqual(self.query(tracks, layer_ids='0'),
                         [dict(layer_id='0', name='Track 0', frames=tracks[0])])
        result = self.query(tracks, first=0, last=4, summary=True)
        self.assertEqual(result[0], dict(layer_id='0', name='Track 0', count=3, first=0, last=4))
        for row in result[1:]:
            self.assertEqual((row['count'], row['first'], row['last']), (0, None, None))
        self.assertEqual(self.query(tracks, first=2, last=2, summary=True)[0]['count'], 1)

    def test_summary_size_independent_of_key_list(self):
        tracks = [range(900)] * 13
        small = self.query(tracks, summary=True)
        full = self.query(tracks)
        for row, base in zip(small, full):
            self.assertEqual(row['count'], len(base['frames']))
            self.assertEqual((row['first'], row['last']), (0, 899))
            self.assertNotIn('frames', row)
        self.assertLess(len(json.dumps(small)), len(json.dumps(full)) // 20)

    def test_invalid_summary_does_not_touch_scene(self):
        with patch.object(_core, 'domain_scene') as get_scene:
            for options in (dict(summary='false'), dict(summary=True, details=True)):
                with self.assertRaises(ValueError):
                    Keyframe.list_keys(**options)
            get_scene.assert_not_called()
