"""Offline guards for scene state, collision scope and glTF resources."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from CascadeurTools import FBX, Jobs, Scene, _core, _state


class IntegrationGuards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'test.gltf'
        self.doc = dict(asset={'version':'2.0'},
                        buffers=[dict(uri='data:application/octet-stream;base64,YWJj', byteLength=3)],
                        bufferViews=[dict(buffer=0,byteLength=3)])

    def inspect(self):
        self.path.write_text(json.dumps(self.doc),encoding='utf-8')
        return FBX.inspect_gltf(self.path)

    def test_embedded_and_relative_binary(self):
        self.assertEqual(self.inspect()['buffers'],[3])
        self.path.with_name('part 1.bin').write_bytes(b'abc')
        self.doc['buffers'][0]['uri']='part%201.bin'
        self.assertEqual(self.inspect()['external'],['part%201.bin'])

    def test_buffer_and_view_overrun(self):
        self.doc['buffers'][0]['byteLength']=4
        with self.assertRaisesRegex(ValueError,'truncated'):
            self.inspect()
        self.doc['buffers'][0]['byteLength']=3
        self.doc['bufferViews'][0]['byteOffset']=1
        with self.assertRaisesRegex(ValueError,'bufferView'):
            self.inspect()

    def test_bad_image_prevents_native_import(self):
        self.doc['images']=[dict(bufferView=1)]
        self.path.write_text(json.dumps(self.doc),encoding='utf-8')
        with patch.object(_core,'domain_scene') as scene, self.assertRaises(ValueError):
            FBX.import_glb(self.path)
        scene.assert_not_called()

    def test_missing_or_remote_resource(self):
        for uri in ('no.bin','https://example.org/part.bin','../outside.bin','data:;base64,??'):
            self.doc['buffers'][0]['uri']=uri
            with self.subTest(uri=uri),self.assertRaises(ValueError):
                self.inspect()

    def test_binary_is_not_text(self):
        self.path.write_bytes(b'glTF\x02\x00')
        with self.assertRaises(ValueError):
            FBX.inspect_gltf(self.path)

    def test_solver_completion_is_not_contact_evidence(self):
        warning=b'Pro License Required for Full AutoPhysics.'
        self.path.write_bytes(warning+b'Fix collisions solved\nAutophysics core finished')
        with patch.object(Jobs,'_log',return_value=self.path), patch.object(_core,'app') as app:
            app.return_value.is_pro_features_available.return_value=True
            self.assertEqual(Jobs._solver_report(0),(True,'floor_only'))
            self.assertEqual(Jobs._solver_report(len(warning)),(True,'pro_available'))
            app.return_value.is_pro_features_available.return_value=False
            self.assertEqual(Jobs._solver_report(len(warning)),(True,'unverified'))

    def test_tools_without_names(self):
        named=Mock()
        named.name.return_value='Named'
        with patch.object(_core,'app') as app:
            app.return_value.get_tools_manager.return_value.tools.return_value=[named, object()]
            self.assertEqual(Scene.tools(),['Named','object'])

    def test_save_check_and_reject_changed_scene(self):
        path=self.path.with_suffix('.casc')
        path.write_bytes(b'fixture')
        state=dict(tools=['a'],settings={'alpha':76},opaque_controls=[])
        with patch.object(Scene,'current',return_value=dict(path=str(path))), \
                patch.object(Scene,'save_as',return_value=dict(status='saved')) as save, \
                patch.object(_state,'capture',return_value=state) as capture:
            saved=Scene.save_workspace(path)
            self.assertTrue(Path(saved['companion']).is_file())
            self.assertEqual(Scene.restore_workspace(check_only=True)['remaining'],[])
            with self.assertRaises(FileExistsError):
                Scene.save_workspace(path)
            save.assert_called_once()
            capture.reset_mock()
            path.write_bytes(b'new contents')
            with self.assertRaisesRegex(ValueError,'SHA-256'):
                Scene.restore_workspace()
            capture.assert_not_called()

    def test_check_only_reports_partial_without_writes(self):
        with patch.object(Scene,'current',return_value=dict(path='x.casc')), \
                patch.object(_state,'_load',return_value=dict(tools=[],settings={'x':2},opaque_controls=[])), \
                patch.object(_state,'capture',return_value=dict(tools=[],settings={'x':3},opaque_controls=[])), \
                patch.object(Scene,'select') as select:
            result=Scene.restore_workspace(check_only=True)
            self.assertEqual(result['status'],'partial')
            self.assertEqual(result['remaining'],['/settings/x'])
            select.assert_not_called()
