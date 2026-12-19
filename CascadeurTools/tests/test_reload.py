"""Regression tests for reload_tools alias synchronization."""
import unittest

import CascadeurTools as ct
from CascadeurTools import _core


class TestReloadAliases(unittest.TestCase):
    def test_alias_identity_after_reload(self):
        ct.reload_tools()
        self.assertIs(ct.CascadeurError, _core.CascadeurError)
        self.assertIs(ct.CapabilityError, _core.CapabilityError)
        self.assertIs(ct.ModifyError, _core.ModifyError)
        self.assertIs(ct.jsonable, _core.jsonable)

    def test_new_modify_error_is_captured(self):
        ct.reload_tools()
        with self.assertRaises(ct.ModifyError):
            raise _core.ModifyError('test')


if __name__ == '__main__':
    unittest.main()
