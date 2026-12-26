"""Strict timing adapter for trusted single-take baked binary FBX files."""
from fractions import Fraction
import struct
import zlib
from . import AnimationTiming as timing

_MODES = {1:120,2:100,3:60,4:50,5:48,6:30,7:30,8:'30000/1001',9:'30000/1001',
          10:25,11:24,12:1000,13:'24000/1001',15:96,16:72,17:'60000/1001',18:'120000/1001'}
_MAGIC = b'Kaydara FBX Binary  \x00\x1a\x00'


def _one(items,name):
    found = [node for node in items if node[0]==name]
    if len(found)!=1:
        raise ValueError('Expected one '+name.decode())
    return found[0]


def _decode(data,node):
    _,_,start,end,_ = node
    if end-start<13 or data[start:start+1]!=b'l':
        raise ValueError('Expected int64 KeyTime array')
    count,encoding,size = struct.unpack_from('<III',data,start+1)
    if size!=end-start-13 or encoding not in (0,1) or not 2<=count<=500001:
        raise ValueError('Invalid key time array')
    raw = data[start+13:end]
    if encoding:
        stream = zlib.decompressobj()
        raw = stream.decompress(raw,count*8+1)
        if not stream.eof or stream.unused_data:
            raise ValueError('Invalid compressed key times')
    if len(raw)!=count*8:
        raise ValueError('Wrong key time count')
    return raw


class Binary:
    def __init__(self,data):
        if data[:23]!=_MAGIC or len(data)<64:
            raise ValueError('Use baked binary FBX')
        self.data = data
        self.version, = struct.unpack_from('<I',data,23)
        if not 7100<=self.version<=7700:
            raise ValueError('Unsupported binary FBX version')
        self.head = struct.Struct('<QQQB' if self.version>=7500 else '<IIIB')
        self.roots = list(self._nodes(27,len(data)))
        settings = self._child(_one(self.roots,b'GlobalSettings'))
        props = self._fields(_one(settings,b'Properties70'))
        self.mode = self._scalar(props,b'TimeMode',b'I')
        self.custom = self._scalar(props,b'CustomFrameRate',b'D',optional=True)
        mode = self._get(self.mode,'i')
        rate = self._get(self.custom,'d') if mode==14 and self.custom else _MODES.get(mode)
        if rate is None:
            raise ValueError('Unsupported or implicit time mode')
        self.fps = timing._rate(rate)
        self.fields = []
        self.spans = []
        self._span_fields(props,b'TimeSpan',global_span=True)
        objects = self._child(_one(self.roots,b'Objects'))
        stack = self._child(_one(objects,b'AnimationStack'))
        if stack:
            fields = self._fields(_one(stack,b'Properties70'))
            for prefix in (b'Local',b'Reference'):
                self._span_fields(fields,prefix)
        if any(n[0]==b'Takes' for n in self.roots):
            takes = self._child(_one(self.roots,b'Takes'))
            if any(t[0]==b'Take' for t in takes):
                for tag,_,start,end,_ in self._child(_one(takes,b'Take')):
                    if tag in (b'LocalTime',b'ReferenceTime'):
                        if end-start!=18 or data[start]!=76 or data[start+9]!=76:
                            raise ValueError('Invalid take times')
                        self._span(start+1,start+10,False)
        if not self.spans or len(set(self.spans))!=1:
            raise ValueError('Missing or contradictory take spans')
        first,last = self.spans[0]
        if first!=0 or last<=first:
            raise ValueError('Require a nonempty zero-origin take')
        self.arrays = []
        raw = None
        for obj in objects:
            if obj[0]!=b'AnimationCurve':
                continue
            curve = self._child(obj)
            keys = _one(curve,b'KeyTime')
            values = _one(curve,b'KeyValueFloat')
            arr = _decode(data,keys)
            if (data[values[2]]!=102 or self._get(values[2]+1,'I')!=len(arr)//8 or
                    raw is not None and raw!=arr):
                raise ValueError('Bake every curve to the same time grid')
            raw = arr
            self.arrays.append(keys)
        if not raw:
            raise ValueError('No baked animation curves')
        self.count = len(raw)//8
        ticks = struct.unpack('<%dq'%self.count,raw)
        rates = [hz for hz in (46186158000,141120000) if abs(hz/self.fps-ticks[1])<=1]
        if len(rates)!=1 or ticks[0]!=0:
            raise ValueError('Declared frame rate and sample grid disagree')
        self.hz = rates[0]
        self.grid = self.hz/self.fps
        self.error = max(abs(t*self.fps.numerator-i*self.hz*self.fps.denominator)
                         for i,t in enumerate(ticks))/self.fps.numerator
        if self.error>1 or min(abs(t-last) for t in ticks[-2:])>1:
            raise ValueError('Irregular key times or unsupported take range')
        self.samples = self.count-int(abs(ticks[-1]-last)>1)
        if self.samples<2 or abs((self.samples-1)*self.grid-last)>1:
            raise ValueError('Take endpoint does not match the intended clock')

    def _nodes(self,start,end):
        while start<end:
            if start+self.head.size>end:
                raise ValueError('Truncated node')
            stop,_,size,n = self.head.unpack_from(self.data,start)
            if not stop:
                return
            tag = start+self.head.size
            if not n or not tag+n+size<=stop<=end:
                raise ValueError('Invalid FBX node offsets')
            yield self.data[tag:tag+n],start,tag+n,tag+n+size,stop
            start = stop

    def _child(self,node):
        return list(self._nodes(node[3],node[4]))

    def _get(self,offset,fmt):
        return struct.unpack_from('<'+fmt,self.data,offset)[0]

    def _fields(self,node):
        result = {}
        for name,_,p,end,_ in self._child(node):
            if name!=b'P' or self.data[p]!=83:
                continue
            field = self.data[p+5:p+5+self._get(p+1,'I')]
            if field in result:
                raise ValueError('Duplicate timing property')
            result[field] = (p,end)
        return result

    def _scalar(self,props,key,kind,optional=False):
        if optional and key not in props:
            return None
        p,end = props.get(key,(0,0))
        for _ in range(4):
            if p+5>end or self.data[p]!=83:
                raise ValueError('Missing or malformed '+key.decode())
            p += 5+self._get(p+1,'I')
        if p+1+(4 if kind==b'I' else 8)!=end or self.data[p:p+1]!=kind:
            raise ValueError('Unexpected timing property type')
        return p+1

    def _span_fields(self,props,prefix,global_span=False):
        a,b = [self._scalar(props,prefix+k,b'L',True) for k in (b'Start',b'Stop')]
        if a or b:
            self._span(a,b,global_span)

    def _span(self,a,b,global_span):
        start = self._get(a,'q') if a else 0
        end = self._get(b,'q') if b else 0
        if not global_span and (start or end):
            self.spans.append((start,end))
        if b and (global_span or end):
            if start:
                raise ValueError('Require zero-origin timing fields')
            self.fields.append(b)

    def info(self):
        return dict(version=self.version,clock=timing.clock(str(self.fps),self.samples),
                    time_mode=self._get(self.mode,'i'),ticks_per_second=self.hz,
                    curves=len(self.arrays),postroll=self.count-self.samples,
                    max_tick_error=self.error,stop_tick=self.spans[0][1])

    def convert(self,target):
        rate = timing._rate(target)
        mode = next((k for k,v in _MODES.items() if Fraction(v)==rate),14)
        out = bytearray(self.data)
        struct.pack_into('<i',out,self.mode,mode)
        if mode==14 and (not self.custom or Fraction(str(float(rate)))!=rate):
            raise ValueError('Custom rate cannot be represented exactly')
        if self.custom:
            struct.pack_into('<d',out,self.custom,float(rate) if mode==14 else -1.)
        ticks = [round(i*self.hz/rate) for i in range(self.count)]
        if ticks[-1]>=2**63:
            raise ValueError('Take exceeds FBX clock range')
        for offset in self.fields:
            struct.pack_into('<q',out,offset,ticks[self.samples-1])
        payload = struct.pack('<cIII',b'l',self.count,0,8*self.count)+struct.pack('<%dq'%self.count,*ticks)
        if all(n[3]-n[2]==len(payload) for n in self.arrays):
            for n in self.arrays:
                out[n[2]:n[3]] = payload
            return bytes(out)
        # Replacing compressed arrays changes absolute end offsets, even on later siblings.
        if len(payload)*len(self.arrays)+len(out)>384*1024**2:
            raise ValueError('Expanded file too large')
        keys = {n[1] for n in self.arrays}
        buf = bytearray(out[:27])

        def emit(node,depth):
            if depth>96:
                raise ValueError('Excessive nesting')
            _,start,p,q,end = node
            at = len(buf)
            _,count,_,size = self.head.unpack_from(out,start)
            buf.extend(out[start:p])
            props = payload if start in keys else out[p:q]
            buf.extend(props)
            for sub in self._child(node):
                emit(sub,depth+1)
                q = sub[4]
            buf.extend(out[q:end])
            self.head.pack_into(buf,at,len(buf),count,len(props),size)

        for root in self.roots:
            emit(root,0)
        tail = self.roots[-1][4]
        marker = tail+self.head.size+16
        if len(out)<marker+144 or self._get(len(out)-140,'I')!=self.version:
            raise ValueError('Unknown binary footer')
        buf.extend(out[tail:marker])
        buf.extend(bytes(-len(buf)%16))
        buf.extend(out[-144:])
        return bytes(buf)
