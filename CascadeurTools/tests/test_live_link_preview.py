"""No editor, socket or live setting changes. Simulated receiver and lifecycle checks."""
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from CascadeurTools import LiveLinkPlayback as play, LiveLinkMulticast as group, _core


class Playback(TestCase):
    def setUp(self):
        saved = getattr(sys,play._SLOT,None)
        self.addCleanup(setattr,sys,play._SLOT,saved)
        setattr(sys,play._SLOT,None)

    def test_bad_params(self):
        for args in [(0,1,True,5),(-1,3,30,5),(1,1,30,5),(0,61,30,2),(1,10,30,float('nan'))]:
            with self.assertRaises(ValueError):
                play._params(*args)
        with self.assertRaises(ValueError):
            play._mapping('arbitrary')
        with self.assertRaises(ValueError):
            play._arc([0]*4,[0]*4)
        self.assertEqual(play._arc([1,0,0,0],[-1,0,0,0]),0)

    def test_stop_reentry(self):
        records = []
        play._session_start('cascadeur',3,records.append)
        play.status()['active']=False
        self.assertTrue(play.status()['active'])
        with self.assertRaises(RuntimeError):
            play._session_start('ue',2,None)
        play.stop()
        play.stop()
        self.assertEqual(len(records),1)
        self.assertFalse(play.status()['active'])

    def test_timeout(self):
        s=play._session_start('ue',3,None)
        s['deadline']=0
        play._tick(s,lambda t:self.fail('Must not tick'))()
        self.assertEqual(play.status()['reason'],'timeout')

    def test_error_path_restores_boost(self):
        for old in (False,True):
            setting = {play._SETTING:old}
            actor = SimpleNamespace(get_editor_property=setting.get,
                                    set_editor_property=lambda k,v,_:setting.update({k:v}))
            u=SimpleNamespace(find_object=lambda *_:actor,
                              PropertyAccessChangeNotifyMode=SimpleNamespace(NEVER=0))
            s=play._session_start('ue',3,None)
            play._boost(u,s)
            self.assertFalse(setting[play._SETTING])
            s['unregister']=lambda:1/0
            play._tick(s,lambda t:1/0)()
            self.assertEqual(setting[play._SETTING],old)
            self.assertEqual(play.status()['reason'],'error')
            self.assertEqual(len(play.status()['cleanup_errors']),1)

    def test_peer_error(self):
        class Buffer(bytearray):
            def close(self):
                self.finished=True
        buf=Buffer(64)
        s=play._session_start('ue',3,None)
        s.update(buf=buf,attached=True)
        play.stop()
        self.assertEqual(play._read(buf,play._ACK),play._STOP)
        self.assertTrue(buf.finished)


class Membership(TestCase):
    def test_reject_other_endpoints(self):
        self.assertEqual(group._pair([(6666,10),(5454,11)]),(11,10))
        for rows in [[],[(6666,2)],[(6666,4),(5454,5),(6666,3)],[(6666,1),(5455,2)]]:
            with self.assertRaises(RuntimeError):
                group._pair(rows)

    def test_reject_wrong_session(self):
        row=dict(pid=22,joined=True,checked=False)
        pair=(11,10)
        def guard(r=row,enable=False,previous=None,removed=True,confirm=True):
            group._guard(r,pair,enable,previous,22,removed,confirm)
        guard()
        guard(dict(row,joined=False),True,pair)
        for changes in (dict(pid=12),dict(checked=True),dict(joined=False),dict(joined=None)):
            with self.assertRaises(RuntimeError):
                guard(dict(row,**changes))
        for changes in (dict(removed=1),dict(confirm=False),dict(enable=1),dict(enable=True),
                        dict(r=dict(row,joined=False),enable=True,previous=(2,3))):
            with self.assertRaises(RuntimeError):
                guard(**changes)

    def test_no_native_start_while_suspended(self):
        with patch.object(sys,group._TOKEN,(11,10),create=True):
            with self.assertRaises(_core.CapabilityError):
                _core._check_action('View.Live Link (Start UE connection)')

    def test_reject_unconfirmed_before_probe(self):
        with patch.object(group,'_probe') as probe:
            with self.assertRaises(RuntimeError):
                group.set_joined(False,expected_pid=12)
            probe.assert_not_called()



class SimulatedUE(TestCase):
    """Exercise the live callback contract without loading either editor."""
    def test_force_recheck_then_disconnect(self):
        NS=SimpleNamespace
        sequence=NS(get_display_rate=lambda:NS(numerator=30,denominator=1),
                    get_playback_start=lambda:0,get_playback_end=lambda:2,get_binding_id=lambda b:b)
        clip=object()
        class Track:
            def get_sections(self):
                return [NS(is_active=lambda:True,get_editor_property=lambda name:NS(animation=clip))]
        binding=NS(get_tracks=lambda:[Track()])
        good=NS(x=0,y=0,z=0,w=1)
        bad=NS(x=1,y=0,z=0,w=0)
        poses=iter([bad,good])
        comp=NS(get_bone_index=lambda b:1,get_socket_transform=lambda *args:NS(rotation=next(poses)))
        obj=NS(get_path_name=lambda:'test',get_component_by_class=lambda c:comp)
        clip=NS(get_path_name=lambda:'clip')
        seek=[]
        callbacks={}
        ed=NS(get_current_level_sequence=lambda:sequence,get_focused_level_sequence=lambda:sequence,
              is_playing=lambda:False,get_bound_objects=lambda b:[obj],
              get_global_position=lambda:NS(frame=NS(frame_number=NS(value=0),sub_frame=0)),
              set_global_position=seek.append)
        subject=[NS(subject_name=NS(name='root'))]
        ue=NS(LevelSequenceEditorBlueprintLibrary=ed,UnrealEditorSubsystem=object,
              get_editor_subsystem=lambda c:NS(get_game_world=lambda:None),
              LiveLinkBlueprintLibrary=NS(get_live_link_subjects=lambda *args:subject),
              SkeletalMeshComponent=object,MovieSceneSkeletalAnimationTrack=Track,
              AnimationLibrary=NS(get_num_keys=lambda c:2,get_animation_track_names=lambda c:['arm'],
                                  get_bone_pose_for_frame=lambda *args:NS(rotation=good)),
              RelativeTransformSpace=NS(RTS_PARENT_BONE_SPACE=1),
              register_slate_post_tick_callback=lambda cb:callbacks.update(tick=cb) or 'tick',
              unregister_slate_post_tick_callback=callbacks.pop)
        with patch.dict(sys.modules,unreal=ue), patch.object(sys,play._SLOT,None,create=True), \
                patch.object(play,'_mapping',lambda _:play.mmap.mmap(-1,64)):
            play.listen(sequence,[(binding,clip,['arm'])],0,1)
            buf=play._session()['buf']
            play._put(buf,play._REQUEST,1)
            callbacks['tick']()
            self.assertEqual(len(seek),1)
            self.assertEqual(play._read(buf,play._ACK),1)
            self.assertEqual(play.status()['forced'],1)
            subject.clear()
            play._put(buf,play._REQUEST,2)
            callbacks['tick']()
            self.assertFalse(callbacks)
            self.assertTrue(buf.closed)
            self.assertIn('subjects changed',play.status()['error'])
