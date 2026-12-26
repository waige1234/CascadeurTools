import copy
import math
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from CascadeurTools import AnimationTiming as T, FBX, _fbx_clock as F
from CascadeurTools.tests.test_quality import sample


def fixture(compressed=False, version=7700, postroll=False, bad=False):
    """Small timing-only binary fixture, never sent to a native importer."""
    b = bytearray(F._MAGIC+struct.pack('<I',version))
    header = struct.Struct('<QQQB' if version>=7500 else '<IIIB')

    def node(name,props=b'',children=(),count=0):
        start = len(b)
        b.extend(bytes(header.size)+name+props)
        for sub in children:
            node(*sub)
        if children:
            b.extend(bytes(header.size))
        header.pack_into(b,start,len(b),count,len(props),len(name))

    def prop(name,t,v):
        p = b'S'+struct.pack('<I',len(name))+name+b'S\0\0\0\0'*3
        return (b'P',p+t+struct.pack({b'I':'<i',b'L':'<q',b'D':'<d'}[t],v),(),5)

    step = 46186158000//30
    node(b'GlobalSettings',b'',[(b'Properties70',b'',[
        prop(b'TimeMode',b'I',6),prop(b'CustomFrameRate',b'D',-1.)])])
    stack = (b'AnimationStack',b'',[(b'Properties70',b'',[
        prop(b'LocalStart',b'L',0),prop(b'LocalStop',b'L',2*step)])])
    n = 3+int(postroll)

    def curve(delta):
        raw = struct.pack('<%dq'%n,*(i*step+delta*(i==1) for i in range(n)))
        encoded = zlib.compress(raw) if compressed else raw
        times = struct.pack('<cIII',b'l',n,int(compressed),len(encoded))+encoded
        values = struct.pack('<cIII',b'f',n,0,n*4)+bytes(n*4)
        return (b'AnimationCurve',b'',[(b'KeyTime',times,(),1),(b'KeyValueFloat',values,(),1)])

    node(b'Objects',b'',[stack,curve(0),curve(2 if bad else 0)])
    node(b'Takes',b'',[(b'Take',b'',[(b'LocalTime',struct.pack('<cqcq',b'L',0,b'L',step*2),(),2)])])
    b.extend(bytes(header.size+16))
    b.extend(bytes(-len(b)%16+4)+struct.pack('<I',version)+bytes(136))
    return bytes(b)


class Timing(unittest.TestCase):
    def test_fraction(self):
        self.assertEqual(T.clock('24000/1001',25)['duration'],'1001/1000')
        self.assertEqual(T.clock([30000,1001],31,start=-30)['end_seconds'],'0')
        self.assertNotEqual(T.clock(23.976,2),T.clock('24000/1001',2))

    def test_bad_rate(self):
        for r in [0,False,-10,math.nan,'1/0',[0,1],[1,False]]:
            with self.assertRaises(ValueError):
                T.clock(r,2)

    def test_end(self):
        p = T.plan(24,'24000/1001',30,details=True)
        self.assertEqual(p['target']['count'],30)
        self.assertAlmostEqual(p['end_drift_seconds'],.007375)
        self.assertEqual(T.plan(24,'24000/1001',30,end='floor')['target']['count'],29)
        self.assertEqual(T.plan(61,60,24)['collisions'],36)

    def test_slerp(self):
        a = sample([0,2],[0,270])
        b = T.resample(a,30,60)['sample']
        self.assertEqual(b['tracks']['a']['values']['position'][1][0],1)
        self.assertTrue(T.compare(sample([0,1,2],[0,-45,-90]),b,60,60)['ok'])
        self.assertTrue(T.compare(a,b,30,60)['ok'])

    def test_dropped_spike(self):
        a = sample([0,2,0])
        b = T.resample(a,60,30)['sample']
        report = T.compare(a,b,60,30)
        self.assertFalse(report['ok'])
        self.assertTrue(report['at_observed']['ok'])
        self.assertEqual(report['at_source']['metrics']['position']['max'],2)

    def test_proxy(self):
        a = sample([0,1,2])
        self.assertFalse(T.compare(a,a,'30000/1001',30)['ok'])
        check = T.compare(a,a,'30000/1001',30,mode='index')
        self.assertTrue(check['ok'])
        self.assertFalse(check['duration_ok'])
        self.assertFalse(T.compare(a,sample([0,1,2,2]),24,30,mode='index')['ok'])

    def test_name_and_parent(self):
        a = sample([0])
        b = copy.deepcopy(a)
        b['tracks']['a']['name'] = 'hand'
        with self.assertRaises(ValueError):
            T.compare(a,b,30,30)
        self.assertTrue(T.compare(a,b,30,30,mapping={'arm':'hand'})['ok'])
        b['tracks']['a']['parent'] = None
        with self.assertRaises(ValueError):
            T.compare(a,b,30,30,mapping={'arm':'hand'})

    def test_sparse(self):
        a = sample([0,1])
        a.update(frames=[0,2],frame_count=3)
        with self.assertRaises(ValueError):
            T.resample(a,24,30)

    def test_round_trip(self):
        for version in (7400,7700):
            for packed in (True,False):
                for extra in (True,False):
                    source = F.Binary(fixture(packed,version,extra))
                    for fps in ['24000/1001','30000/1001','25','27.5']:
                        via = F.Binary(source.convert(fps))
                        self.assertEqual(via.info()['postroll'],int(extra))
                        self.assertEqual(via.samples,3)
                        self.assertEqual(F.Binary(via.convert(30)).info(),source.info())

    def test_bad_grid(self):
        for data in (b'ASCII',fixture(bad=True),fixture()[:90]):
            with self.assertRaises(ValueError):
                F.Binary(data)

    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/'source.fbx'
            dst = Path(folder)/'proxy.fbx'
            src.write_bytes(fixture(True))
            self.assertFalse(FBX.calibrate(src,dst,'24000/1001')['applied'])
            self.assertFalse(dst.exists())
            with self.assertRaises(ValueError):
                FBX.calibrate(src,dst,25,expected_fps=24,apply=True)
            self.assertTrue(FBX.calibrate(src,dst,'24000/1001',apply=True)['applied'])
            self.assertEqual(FBX.inspect_timing(dst)['clock']['rate'],'24000/1001')
            with self.assertRaises(FileExistsError):
                FBX.calibrate(src,dst,30,apply=True)
            self.assertEqual(src.read_bytes(),fixture(True))

    def test_wrong_proxy(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder)/'source.fbx'
            dst = Path(folder)/'proxy.fbx'
            src.write_bytes(fixture())
            data = bytearray(fixture())
            data[data.index(b'KeyValueFloat')+26] = 1
            dst.write_bytes(data)
            with self.assertRaisesRegex(ValueError,'derive'):
                FBX.verify_import(sample([0,1,2]),src,proxy=dst)

    def test_refuse_failed_check(self):
        with patch.object(FBX,'verify_import',return_value=dict(ok=False)), \
                patch.object(FBX,'export_calibrated') as export:
            self.assertFalse(FBX.restore_timing({},'a','b','c',apply=True)['applied'])
            export.assert_not_called()
