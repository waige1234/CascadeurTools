"""Offline invariants for the installed-build audit and the structured bridge."""
import inspect
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import CascadeurTools as ct
from CascadeurTools import API, Audit, Controller, Keyframe, Menu, Viewport, Bridge


class AuditTests(unittest.TestCase):
    def test_stub_rebuild(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'__init__.pyi').write_text(
                'class C:\n    def __init__(self, n:int): ...\n    @property\n'
                '    def n(self) -> int: ...\n    @n.setter\n    def n(self,x:int): ...\n'
                '    def _hidden(self): ...\n    None: int\n',encoding='utf8')
            dest=root/'api.json'
            self.assertEqual(API.build_stub_index(root,dest)['symbols'],5)
            data=json.loads(dest.read_text(encoding='utf8'))
            self.assertEqual([r['kind'] for r in data['symbols']],
                             ['class','constructor','property','setter','attribute'])
            self.assertEqual(data['symbols'][-1]['path'],'csc.C.None')
            self.assertEqual(len(data['stub_hashes']['__init__.pyi']),64)

    def test_install_index(self):
        self.assertEqual(API.stub_index()['total'],1783)
        self.assertEqual(API.actions()['total'],597)
        self.assertEqual(len({i['id'] for i in Menu._catalog()}),597)

    def test_read_only(self):
        class Obj:
            @property
            def value(self):
                raise AssertionError('Descriptor evaluated')
        self.assertIsInstance(Audit._resolve(Obj,'csc.value'),property)

    def test_catalog_routes(self):
        for row in Menu._catalog():
            route=Menu._route(row['id'],bool(row.get('menus')))
            fn=ct._function(route['op'])
            args={**route.get('args',{}),**dict.fromkeys(route.get('required',[]))}
            inspect.signature(fn).bind(**args)
        self.assertEqual(Menu._route('SelectionGroups.MultiSelection.Group Additional2 9',False)
                         ['args'],dict(index=29,multi=True))

    def test_inventory(self):
        with patch.object(Menu,'_catalog',return_value=[dict(id='A',verification='menu_observed'),
                        dict(id='C',verification='documented')]),patch.object(Menu,'_bundled',return_value=[]),patch.object(
                        Menu,'_live',return_value=[{'id':'B'},{'id':'B'}]):
            report=Audit.menus(True)
        self.assertEqual(report['historical_only'],['A'])
        self.assertEqual(report['missing_from_catalog'],['B'])
        self.assertEqual((report['total'],report['live'],report['paths']),(3,1,2))

    def test_no_overwrite(self):
        with TemporaryDirectory() as folder,self.assertRaises(FileExistsError):
            Audit.save(folder)

    def test_protected_dispatch(self):
        with patch.object(Menu,'_live',return_value=[]),patch.object(Menu._core,'action') as action:
            for name in ('Application.Exit','File.Open','Scene.Delete objects','Timeline.Play',
                         'View.AutoInterpolation_Interpolations','Commands.Add.Transform'):
                with self.assertRaises(ValueError):
                    Menu.dispatch(name,allow_unlisted=True)
            with self.assertRaises(ValueError):
                Menu.dispatch('Timeline.Next frame')
            action.assert_not_called()

    def test_disabled(self):
        name='Timeline.Next frame'
        with patch.object(Menu,'_live',return_value=[dict(id=name,enabled=False)]),self.assertRaises(ValueError):
            Menu.dispatch(name)

    def test_native_refs(self):
        arg={'$map':[[{'$tuple':['key',1]},{'$slice':[[1,2,3],0,2]}]]}
        self.assertEqual(API._decode(arg),{('key',1):[1,2]})
        self.assertEqual(API._decode({'$item':[{'$keys':arg},0]}),('key',1))

    def test_silent_steps_and_typed_receiver(self):
        csc=SimpleNamespace(Example=lambda:SimpleNamespace(value=4))
        with patch.object(API._core,'csc',return_value=csc):
            result=API.pipeline([{'target':{'$type':'csc.Example'},'get':'value','as':'n','emit':False},
                                 {'target':'n','call':'bit_length'}])
        self.assertEqual(result,[3])

    def test_reject_before_writes(self):
        for bad in ({'call':'_private'},{'get':'ok','value':4},{'call':'f','emit':1},{'set':'name'},
                    {'call':'play_to_images_sequence'},{'call':'play_to_video_file'}):
            with patch.object(API,'_target') as target,self.assertRaises(ValueError):
                API.pipeline([{'target':'x','call':'f'},dict(bad,target='x')])
            target.assert_not_called()

    def test_slots(self):
        for value in (-1,30,True,'2'):
            with self.assertRaises(ValueError):
                Controller._slot(value)

    def test_interpolation_ids(self):
        names={Keyframe._section_action(f,v,i) for f,options in Keyframe._MENUS.items()
               for v in options for i in (False,True)}
        self.assertEqual(len(names),24)
        self.assertLessEqual(names,{a['id'] for a in Menu._catalog()})

    def test_unsupported_view(self):
        with patch.object(Viewport,'components',return_value={'X':{'visible':None}}),self.assertRaises(ValueError):
            Viewport.display({'X':{'visible':True}})

    def test_render_options(self):
        for name in ('image.jpg','render.mp4'):
            with self.assertRaises(ValueError):
                Viewport.render(name)

    def test_render_cleanup(self):
        try:
            import PIL
        except ImportError:
            self.skipTest('Pillow is optional')
        with TemporaryDirectory() as root,patch.object(Bridge,'run_script',side_effect=[
                {'value':"{'frame':1,'frame_count':3}"},{'value':'1'}]) as calls:
            with self.assertRaises(ValueError):
                Bridge.render_range(Path(root)/'out',1,3)
            self.assertEqual(calls.call_count,2)
            self.assertFalse((Path(root)/'out').exists())

    def test_pending_render_other_scene(self):
        with patch.object(Viewport,'_capture_scene',('token',object(),2)),patch.object(
                Viewport._core,'domain_scene',return_value=object()):
            self.assertFalse(Viewport.render_state()['original_scene'])
            with self.assertRaises(RuntimeError):
                Viewport.render_state(True)

    def test_bundled(self):
        if not (Menu._core.install_root()/'resources/scripts/python').is_dir():
            self.skipTest("Requires local Cascadeur scripts. Set CASCADEUR_HOME to test them.")
        scripts=Menu.scripts(limit=1000)
        self.assertEqual(scripts['total'],93)
        ids={r['id'] for r in Menu._catalog()}
        for item in scripts['items']:
            self.assertIn(item['id'],ids)
            self.assertTrue(item['line'] and item['description'])

    def test_point_constraint_delete(self):
        action='Commands.Constrain.Delete Point Constraints'
        with patch.object(Menu,'_live',return_value=[dict(id=action,enabled=True)]),patch.object(
                Menu._host,'dialog',return_value=None),self.assertRaises(ValueError):
            Menu.dispatch(action,True)
