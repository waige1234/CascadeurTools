"""Read-only audits for the live Cascadeur build. Never invoke methods to infer coverage."""
from collections import Counter
import hashlib
import inspect
import json
from pathlib import Path
from . import API, Menu, _core


def menus(details=False):
    """Compare all source IDs with menu-bar items. Presence is separate from action execution."""
    live = Menu._live()
    catalog = {r['id']:r for r in Menu._catalog()}
    scripts=list(Menu._bundled())
    bundled={r['id']:r for r in scripts if r['id']}
    entries = {k for k,r in catalog.items() if r['verification']!='menu_observed'}
    by_id = {}
    for row in live:
        by_id.setdefault(row['id'],[]).append(row)
    rows = [dict(id=k,risk=Menu._risk(k),source=k in entries,paths=by_id.get(k,[]),
                 route=Menu._route(k,k in by_id),sources=catalog.get(k,{}).get('sources',[]),script=bundled.get(k))
            for k in sorted(catalog.keys()|by_id.keys()|bundled.keys())]
    result = dict(total=len(rows),source=len(entries),live=len(by_id),paths=len(live),
                  live_only=len(by_id.keys()-entries),source_only=len(entries-by_id.keys()),
                  missing_from_catalog=sorted((by_id.keys()|bundled.keys())-catalog.keys()),
                  scripts=len(scripts),unresolved_scripts=[s['file'] for s in scripts if not s['id']],
                  historical_only=sorted(catalog.keys()-entries-by_id.keys()),
                  routes=dict(Counter(r['route']['op'] for r in rows)),
                  risks=dict(Counter(r['risk'] for r in rows)))
    if details:
        result['items'] = rows
    return result


def _resolve(root,path):
    value=root
    for key in path.split('.')[1:]:
        value=inspect.getattr_static(value,key)
    return value


def _runtime(root):
    seen = set()
    def visit(obj,prefix):
        if id(obj) in seen:
            return
        seen.add(id(obj))
        for name in sorted(dir(obj)):
            if name.startswith('_'):
                continue
            key=prefix+'.'+name
            member=inspect.getattr_static(obj,name,None)
            if inspect.ismodule(member):
                if member.__name__.startswith('csc.'):
                    yield from visit(member,key)
                continue
            if inspect.isclass(obj) and name not in vars(obj):
                continue
            yield key
            if inspect.isclass(member) and member.__module__.startswith('csc'):
                yield from visit(member,key)
    return set(visit(root,'csc'))


def _receivers(tools):
    targets=('app actions scene_manager data_source settings tools_manager clipboard status_manager '
             'file_dialogs view boundary viewport viewport_domain groups mirror additive pivot scene '
             'model data behaviour layers selector layer_selector assets').split()
    targets+=[t['target'] for t in tools]+['editor:'+t['name'] for t in tools if 'editor' in t]
    result,errors={},{}
    for target in dict.fromkeys(targets):
        try:
            obj=API._target(target)
            if obj is None:
                raise ValueError('No receiver')
            cls=type(obj)
            result.setdefault(cls.__module__+'.'+cls.__qualname__,[]).append(target)
        except Exception as exc:
            errors[target]=str(exc)
    return result,errors


def _route(symbol,receivers,actual):
    path,kind=symbol['path'],symbol['kind']
    owner,_,name=path.rpartition('.')
    signature=symbol.get('signature','')
    if name in API._UNSAFE_RENDER:
        return dict(via='Bridge.render_range',blocked=True)
    if 'Callable' in signature:
        return dict(via='python_callback',receiver=owner)
    if kind=='constructor':
        return {'via':'$type','type':path}
    if kind=='class':
        return {'via':'type','type':path,'targets':receivers.get(path,[])}
    member=kind in ('property','setter') or actual in ('property','instancemethod') or signature.startswith('(self')
    operation={'callable':'call','setter':'set'}.get(kind,'get')
    return dict(via='API.pipeline',operation=operation,member=name,
                targets=receivers.get(owner,[]) if member else [owner],
                receiver=owner,needs_instance=member and owner not in receivers)


def lookup(query,limit=15,offset=0):
    """Look up native live receivers, argument signatures and invocation routes for one topic."""
    if not isinstance(query,str) or not query.strip():
        raise ValueError('Enter a method or type')
    return Menu._page(native(True)['items'],query,limit,offset)


def native(details=False):
    """Resolve every indexed declaration against the running host, including overloads."""
    root=_core.csc()
    data=json.loads((Path(__file__).parent/'data/api_index.json').read_text(encoding='utf8'))
    base=_core.install_root()/'resources/scripts/stubs/csc'
    hashes={str(p.relative_to(base)):hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*.pyi')}
    stale=sorted(k for k in hashes.keys()|data['stub_hashes'].keys() if hashes.get(k)!=data['stub_hashes'].get(k))
    runtime=_runtime(root)
    tools=API.tools(details=True)
    receivers,errors=_receivers(tools)
    rows=[]
    for symbol in data['symbols']:
        path=symbol['path']
        kind=symbol['kind']
        try:
            obj=_resolve(root,path)
            actual=type(obj).__name__
            if kind=='constructor':
                obj=inspect.getattr_static(obj,'__init__')
                actual=type(obj).__name__
            ok = (inspect.isclass(obj) if kind=='class' else
                  isinstance(obj,property) and obj.fset is not None if kind=='setter' else
                  isinstance(obj,property) if kind=='property' else
                  callable(obj) or isinstance(obj,(staticmethod,classmethod)) if kind in ('constructor','callable')
                  else True)
            result='present' if ok else 'kind_mismatch'
        except AttributeError:
            result,actual='not_found',None
        rows.append(dict(symbol,status=result,runtime_type=actual,route=_route(symbol,receivers,actual)))
    unique={r['path'] for r in rows}
    extra=sorted(runtime-unique)
    report=dict(stubs=len(hashes),stale=stale,declarations=len(rows),unique_paths=len(unique),
                status=dict(Counter(r['status'] for r in rows)),runtime_extra=len(extra),
                routes=dict(Counter(r['route']['via'] for r in rows)),receiver_errors=errors,
                needs_instance=sum(r['route'].get('needs_instance',False) for r in rows),
                tools=len(tools),with_editor=sum('editor' in t for t in tools))
    if details:
        report.update(items=rows,extra=extra,registered=tools)
    return report


def save(folder):
    """Write new full audit files to an unused directory. Existing results are never overwritten."""
    path=Path(folder).expanduser().resolve()
    if path.exists():
        raise FileExistsError(str(path))
    reports=dict(menus=menus(True),native=native(True))
    path.mkdir(parents=True,exist_ok=False)
    out={}
    for name,report in reports.items():
        with (path/(name+'.json')).open('x',encoding='utf8') as stream:
            json.dump(report,stream,indent=2,ensure_ascii=False,allow_nan=False)
        out[name]={k:v for k,v in report.items() if k not in ('items','extra','registered')}
    return dict(folder=str(path),**out)
