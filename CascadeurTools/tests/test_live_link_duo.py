"""Offline regressions only. No source, network, live settings or process operations."""
from unittest import TestCase
from unittest.mock import call, patch

from CascadeurTools import LiveLinkHost as host


class HostGuard(TestCase):
    def setUp(self):
        self.info = dict(pid=22,hwnd=44,born=77,
                         udp=[dict(LocalAddress='127.0.0.1',LocalPort=n) for n in (5454,6666)])
        self.blank = dict(pid=22, hwnd=44, blank_idle=True, preview_idle=True)
        self.permit = dict(owned=True, receiver_removed=True, confirm=True)
        self.idle = dict(ok=True, queued=0)

    def _setup_bridge(self, bridge):
        bridge.health.return_value = self.idle
        bridge.run.return_value = dict(name='untitled.casc', path='', object_count=0, selection_count=0)
        bridge.run_script.return_value = dict(ok=True, value=repr(self.blank))

    def test_audit_is_read_only_and_pid_scoped(self):
        pair = self.info['udp']
        for rows, state, ports in [
                ([], 'clean', []), (pair[::-1], 'native_bound', [5454, 6666]),
                (pair[:1], 'unexpected', [5454]),
                (pair*2, 'unexpected', [5454, 5454, 6666, 6666]),
                ([dict(pair[0], LocalAddress='0.0.0.0'), pair[1]], 'unexpected', [5454, 6666]),
                ([dict(pair[0], LocalPort=10000)], 'unexpected', [10000])]:
            with self.subTest(rows=rows), patch.object(host, '_inspect', return_value=dict(self.info, udp=rows)) as probe, \
                    patch.object(host, 'Bridge') as bridge:
                report = host.audit(22, expected_born=77)
                self.assertEqual((report['pid'], report['born'], report['state'], report['bound_ports']),
                                 (22, 77, state, ports))
                probe.assert_called_once_with(22)
                self.assertFalse(bridge.mock_calls)

    def test_audit_rejects_unconfirmed_identity_or_udp_data(self):
        with patch.object(host, 'inspect') as probe:
            for invalid in [False, 0, -2, '77']:
                with self.assertRaises(ValueError):
                    host.audit(22, expected_born=invalid)
            probe.assert_not_called()
            for changes in [dict(pid=23), dict(born=78), dict(born=None), dict(udp=None), dict(udp=[{}]),
                            dict(udp=[dict(LocalAddress='127.0.0.1', LocalPort=True)])]:
                probe.return_value = dict(self.info, **changes)
                with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                    host.audit(22, expected_born=77)

    def test_preview_or_failed_cleanup_blocks_exit(self):
        with patch('CascadeurTools.LiveLinkPlayback.status') as status:
            for record in [{}, dict(active=True), dict(active=False, cleanup_errors=['restore'])]:
                status.return_value = record
                self.assertFalse(host._preview_idle())
            status.return_value = dict(active=False)
            self.assertTrue(host._preview_idle())
        for change in [dict(preview_idle=False), dict(preview_idle=None)]:
            with self.assertRaisesRegex(RuntimeError, 'Preview'):
                host._guard(self.info, dict(self.blank, **change), 77)
        old = dict(self.blank)
        old.pop('preview_idle')
        with self.assertRaisesRegex(RuntimeError, 'Preview'):
            host._guard(self.info, old, 77)

    def test_reject_uncertain_host(self):
        host._guard(self.info,self.blank,77)
        for changes in [dict(pid=21),dict(hwnd=42),dict(blank_idle=False)]:
            with self.assertRaises(RuntimeError):
                host._guard(self.info,dict(self.blank,**changes),77)
        for changes in [dict(born=78),dict(udp=[]),dict(udp=self.info['udp']*2)]:
            with self.assertRaises(RuntimeError):
                host._guard(dict(self.info,**changes),self.blank,77)

    def test_no_implicit_close(self):
        with patch.object(host,'inspect') as p:
            for options in ({},dict(owned=True,confirm=True),dict(owned=1,confirm=True,receiver_removed=True)):
                with self.assertRaises(ValueError):
                    host.retire_test_host(22,77,**options)
            p.assert_not_called()

    def test_queue_blocks_exit(self):
        with patch.object(host,'_inspect',return_value=self.info) as probe, patch.object(host,'Bridge') as bridge:
            bridge.run_script.return_value={'value':repr(self.blank)}
            bridge.health.return_value={'queued':1}
            with self.assertRaisesRegex(RuntimeError,'Pending'):
                host.retire_test_host(22,77,owned=True,receiver_removed=True,confirm=True)
            probe.assert_called_once_with(22)

    def test_mcp_timeout_cannot_reach_close_or_retry(self):
        for stage in ('health', 'run', 'run_script', 'final_health'):
            with self.subTest(stage=stage), patch.object(host, '_inspect', return_value=self.info) as probe, \
                    patch.object(host, 'Bridge') as bridge:
                self._setup_bridge(bridge)
                if stage == 'final_health':
                    bridge.health.side_effect = [self.idle, TimeoutError()]
                else:
                    getattr(bridge, stage).side_effect = TimeoutError()
                with self.assertRaises(TimeoutError):
                    host.retire_test_host(22, 77, **self.permit)
                probe.assert_called_once_with(22)
                self.assertLessEqual(bridge.run.call_count, 1)
                self.assertLessEqual(bridge.run_script.call_count, 1)

    def test_pending_work_and_uncertain_health_before_exit(self):
        for state in [None, {}, dict(ok=False, queued=0), dict(ok=True, queued=False), dict(ok=True, queued=1)]:
            with self.subTest(state=state), patch.object(host, '_inspect', return_value=self.info) as probe, \
                    patch.object(host, 'Bridge') as bridge:
                self._setup_bridge(bridge)
                bridge.health.side_effect = [self.idle, state]
                with self.assertRaisesRegex(RuntimeError, 'Pending'):
                    host.retire_test_host(22, 77, **self.permit)
                probe.assert_called_once_with(22)

    def test_block_nonblank_workspace_or_mcp_error(self):
        for change in ('nonblank', 'error', 'active'):
            with self.subTest(change=change), patch.object(host, '_inspect', return_value=self.info) as probe, \
                    patch.object(host, 'Bridge') as bridge:
                self._setup_bridge(bridge)
                if change == 'nonblank':
                    bridge.run.return_value['object_count'] = 1
                elif change == 'error':
                    bridge.run_script.return_value['messages'] = [dict(level='Error')]
                else:
                    bridge.run_script.return_value['value'] = repr(dict(self.blank, preview_idle=False))
                with self.assertRaises(RuntimeError):
                    host.retire_test_host(22, 77, **self.permit)
                probe.assert_called_once_with(22)

    def test_only_confirmed_host_and_no_remaining_ports(self):
        for change in [{}, dict(after=self.info['udp']), dict(after=None), dict(born=78), dict(exit_code=False)]:
            closed = dict(self.info, closed=True, exit_code=0, after=[])
            closed.update(change)
            with self.subTest(change=change), patch.object(host, '_inspect', side_effect=[self.info, closed]) as probe, \
                    patch.object(host, 'Bridge') as bridge:
                self._setup_bridge(bridge)
                if change:
                    with self.assertRaisesRegex(RuntimeError, 'clean exit'):
                        host.retire_test_host(22, 77, **self.permit)
                else:
                    self.assertEqual(host.retire_test_host(22, 77, **self.permit), closed)
                self.assertEqual(probe.call_args_list, [call(22), call(22, 77, 44)])
                self.assertEqual(bridge.health.call_count, 2)
