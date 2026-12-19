"""Offline regressions only. No source, network, live settings or process operations."""
from unittest import TestCase
from unittest.mock import patch

from CascadeurTools import LiveLinkHost as host


class HostGuard(TestCase):
    def setUp(self):
        self.info = dict(pid=22,hwnd=44,born=77,
                         udp=[dict(LocalAddress='127.0.0.1',LocalPort=n) for n in (5454,6666)])
        self.blank = dict(pid=22, hwnd=44, blank_idle=True)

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
