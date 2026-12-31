"""External stdlib client for Cascadeur's existing localhost script server.

No new server, executable code files, proxy, dependency or persistent socket.
Never retry a timed out write automatically: completion can be uncertain.
"""
from __future__ import annotations

import ast
import http.client
import time
import json
import urllib.error
import urllib.parse
import urllib.request

from ._core import CascadeurError, install_root, library_root


class BridgeError(CascadeurError):
    pass


def _url(base_url, path):
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('Only the local Cascadeur HTTP server is supported')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('Unexpected credentials/query in server URL')
    host = '[' + parsed.hostname + ']' if ':' in parsed.hostname else parsed.hostname
    return f'http://{host}:{parsed.port or 8765}{path}'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(path, payload=None, base_url='http://127.0.0.1:8765', timeout=35):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(_url(base_url, path), data=data,
                                     headers={'Content-Type': 'application/json; charset=utf-8'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, http.client.HTTPException) as exc:
        raise BridgeError('Cascadeur request failed; check Scripts > MCP > Start script server. '
                          'Do not automatically retry mutations: execution outcome may be unknown. ' + str(exc)) from exc


def health(base_url='http://127.0.0.1:8765', timeout=5):
    """Check server without executing anything inside the scene."""
    return _request('/health', base_url=base_url, timeout=timeout)


def script(request, root=None):
    """Check the wire request locally before generating a run_script expression."""
    from . import validate
    root = str(root or library_root()).replace('\\', '/')
    payload = request if isinstance(request, str) else json.dumps(
        request, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    validate(payload)
    return (f"(__import__('sys').path.insert(0, {root!r}) if {root!r} not in __import__('sys').path else None, "
            f"__import__('CascadeurTools').execute({payload!r}))[-1]")


def run_script(code, base_url='http://127.0.0.1:8765', timeout=35):
    """Call the configured official MCP run_script tool; return its envelope.

    Development/diagnostic escape hatch. Prefer run() for normal library calls.
    No retries: a timeout does not prove a mutation was not executed.
    """
    response = _request('/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                        'params': {'name': 'run_script', 'arguments': {'code': code}}}, base_url, timeout)
    if isinstance(response, dict) and 'error' in response:
        raise BridgeError(str(response['error']))
    invalid = 'Invalid MCP response. Execution outcome unknown. Do not replay mutations.'
    if (not isinstance(response, dict) or response.get('jsonrpc') != '2.0'
            or type(response.get('id')) is not int or response['id'] != 1):
        raise BridgeError(invalid)
    result = response.get('result')
    if not isinstance(result, dict) or type(result.get('isError', False)) is not bool:
        raise BridgeError(invalid)
    blocks = result.get('content')
    if (not isinstance(blocks, list) or len(blocks) != 1 or not isinstance(blocks[0], dict)
            or blocks[0].get('type') != 'text' or not isinstance(blocks[0].get('text'), str)):
        raise BridgeError(invalid)
    try:
        from . import _loads
        envelope = _loads(blocks[0]['text'])
    except ValueError as exc:
        raise BridgeError(invalid) from exc
    if not isinstance(envelope, dict) or type(envelope.get('ok')) is not bool:
        raise BridgeError(invalid)
    if result.get('isError') or not envelope['ok'] or envelope.get('error'):
        raise BridgeError(str(envelope.get('error') or 'Cascadeur rejected the script'))
    messages = envelope.get('messages', [])
    if (not isinstance(envelope.get('value'), str) or not isinstance(messages, list)
            or any(not isinstance(message, dict) for message in messages)):
        raise BridgeError(invalid)
    return envelope


def run(request, base_url='http://127.0.0.1:8765', timeout=35, root=None, envelope=False):
    """Execute a library request; decode official server repr with literal_eval.

    envelope=True retains host messages and transport status. Menu dispatch and
    asynchronous computations still require a subsequent read of their results.
    """
    response = run_script(script(request, root), base_url, timeout)
    if not response.get('ok'):
        raise BridgeError(response.get('error', str(response)))
    try:
        result = ast.literal_eval(response.get('value', ''))
    except (SyntaxError, ValueError) as exc:
        raise BridgeError('Invalid script value. Check the scene before issuing another request.') from exc
    errors = [m for m in response.get('messages', []) if 'error' in str(m.get('level', '')).lower()]
    if errors:
        raise BridgeError('Cascadeur logged errors: ' + json.dumps(errors, ensure_ascii=False))
    return {'result': result, 'messages': response.get('messages', [])} if envelope else result


def _poll_options(interval, max_polls, connection):
    if (type(interval) not in (int, float) or not .1 <= interval <= 30
            or connection.get('envelope', False) is not False):
        raise ValueError('Use plain results and an interval of 0.1 to 30 seconds')
    if max_polls is not None and (type(max_polls) is not int or max_polls < 1):
        raise ValueError('max_polls must be a positive integer or None')


def _receipt(value, *, workflow=False, expected=None):
    statuses = ('pending', 'completed', 'stopped') if workflow else (
        'pending', 'completed', 'blocked', 'failed', 'timeout', 'cancelled')
    if not isinstance(value, dict) or value.get('status') not in statuses:
        raise BridgeError('Invalid asynchronous receipt. Check active jobs and history before continuing.')
    if value['status'] == 'completed' and value.get('ok', True) is not True:
        raise BridgeError('Conflicting completion receipt. Check job history before continuing.')
    if not workflow or value['status'] == 'pending':
        job_id = value.get('job_id')
        if not isinstance(job_id, str) or not job_id or expected is not None and job_id != expected:
            raise BridgeError('Missing or mismatched job ID. Do not resend the operation.')
    return value


def _poll(job_id, workflow, interval, max_polls, connection):
    if not isinstance(job_id, str) or not job_id:
        raise ValueError('Expected a nonempty job ID')
    op = 'Workflow.advance' if workflow else 'Jobs.status'
    count = 0
    while True:
        result = run({'op': op, 'args': {'job_id': job_id}}, **connection)
        # A workflow can move on to a second job during one advance.
        _receipt(result, workflow=workflow, expected=None if workflow else job_id)
        count += 1
        if result['status'] != 'pending':
            return result
        if count == max_polls:
            return dict(result, stopped='poll_limit', client_polls=count)
        job_id = result['job_id']
        time.sleep(interval)


def wait(job_id, interval=0.5, *, max_polls=None, **connection):
    """Poll a job without resubmitting. A poll limit leaves a pending job untouched."""
    _poll_options(interval, max_polls, connection)
    return _poll(job_id, False, interval, max_polls, connection)


def run_job(operation, mode=None, timeout=120, *, max_polls=None, **options):
    """External Python: start and verify one operation via the existing local MCP."""
    _poll_options(.5, max_polls, {})
    job = _receipt(run({'op':'Jobs.start','args':dict(kind=operation,mode=mode,timeout=timeout,**options)}))
    return wait(job['job_id'], max_polls=max_polls) if job['status']=='pending' else job


def run_verified(op, checks, args=None, stable=2, timeout=120, interval=.5, *, max_polls=None):
    """External Python only. Submit once and wait for an observed terminal receipt."""
    _poll_options(interval, max_polls, {})
    request = dict(op=op,checks=checks,args=args,stable=stable,timeout=timeout)
    first = _receipt(run({'op':'Jobs.submit','args':request}))
    return wait(first['job_id'],interval,max_polls=max_polls) if first['status']=='pending' else first


def resume_workflow(job_id, interval=.5, *, max_polls=None, **connection):
    """Advance an existing workflow using its current job ID. Never dispatch Workflow.run."""
    _poll_options(interval, max_polls, connection)
    return _poll(job_id, True, interval, max_polls, connection)


def run_workflow(steps, interval=.5, *, max_polls=None, **connection):
    """External only. Dispatch once, then advance pending jobs on separate MCP requests."""
    _poll_options(interval, max_polls, connection)
    result = _receipt(run({'op':'Workflow.run','args':{'steps':steps}}, **connection), workflow=True)
    if result['status'] != 'pending':
        return result
    time.sleep(interval)
    return resume_workflow(result['job_id'], interval, max_polls=max_polls, **connection)


def run_recovery(path, token, *, max_requests=20, budget=120, interval=.25,
                 stop=None, progress=None, **connection):
    """External only. Bound new requests, never resend or silently adopt a newer token.

    stop() and progress(event) run in the client. On timeout inspect Checkpoint.status.
    The budget limits dispatch, not the duration of an individual native operation.
    """
    import math
    from pathlib import Path
    if (type(max_requests) is not int or not 1 <= max_requests <= 10000
            or type(budget) not in (int, float) or not math.isfinite(budget) or budget <= 0
            or type(interval) not in (int, float) or not .1 <= interval <= 30
            or connection.get('envelope') or not Path(path).is_absolute()
            or any(fn is not None and not callable(fn) for fn in (progress, stop))):
        raise ValueError('Expected absolute path, plain results and bounded calls')
    deadline = time.monotonic() + budget
    event = dict(token=token)
    for count in range(max_requests):
        if count:
            time.sleep(min(interval, max(0, deadline-time.monotonic())))
        if stop is not None and stop():
            return dict(event, requests=count, stopped='client')
        if time.monotonic() >= deadline:
            return dict(event, requests=count, stopped='budget')
        event = run(dict(op='Recovery.advance', args=dict(path=str(path), token=event['token'])),
                    **connection)
        if progress:
            progress(dict(event))
        if event['state'] not in ('ready', 'verifying'):
            return dict(event, requests=count+1, stopped=event['state'])
    return dict(event, requests=max_requests, stopped='limit')


def run_queue(tasks, interval=.5, *, max_polls=None):
    """Validate the entire queue first. Limit polls per job and stop at the first non-completion."""
    from . import _loads, validate
    _poll_options(interval, max_polls, {})
    if not isinstance(tasks,list) or not tasks:
        raise ValueError('Provide a nonempty list of Jobs.submit argument dictionaries')
    # Validate a private snapshot of exactly what can be sent to the host.
    tasks = _loads(json.dumps(tasks, allow_nan=False))
    validate({'batch': [{'op': 'Jobs.submit', 'args': task} for task in tasks]})
    receipts = []
    for task in tasks:
        receipt = run_verified(**task,interval=interval,max_polls=max_polls)
        receipts.append(receipt)
        if receipt['status']!='completed':
            break
    return dict(requested=len(tasks),results=receipts,ok=len(receipts)==len(tasks)
                and receipts[-1]['status']=='completed')


def render_range(folder,first,last,width=1280,height=720,samples=1,video=False,fps=30):
    """External Python. Export new PNGs and optional silent H.264 using Pillow and PyAV."""
    from pathlib import Path
    import uuid
    if (type(first)!=int or type(last)!=int or not 0<=first<=last or type(video)!=bool or
            type(fps)!=int or not 1<=fps<=240 or type(samples)!=int or samples not in (1,2,4,8)
            or any(type(x)!=int or not 16<=x<=8192 or video and x%2 for x in (width,height))):
        raise ValueError('Invalid render interval, size, fps or sample count')
    root=Path(folder).resolve()
    if root.exists():
        raise FileExistsError(str(root))
    if not root.parent.is_dir():
        raise NotADirectoryError(str(root.parent))
    from PIL import Image
    if video:
        import av
        av.Codec('libx264','w')
    token=uuid.uuid4().hex
    def step(frame,**options):
        expr=("__import__('CascadeurTools.Viewport',fromlist=['render'])._sequence("
              f"{token!r},{frame!r},**{options!r})")
        base=library_root().as_posix()
        reply=run_script(f"(__import__('sys').path.insert(0,{base!r}) if {base!r} not in "
                         f"__import__('sys').path else None,{expr})[-1]")
        errors=[m for m in reply.get('messages',[]) if 'error' in str(m.get('level','')).lower()]
        if errors:
            raise BridgeError(str(errors))
        return ast.literal_eval(reply['value'])
    initial=step('start')
    files=[]
    try:
        if last>=initial['frame_count']:
            raise ValueError('Range exceeds animation')
        root.mkdir()
        for index in range(first,last+1):
            path=root/f'frame_{index:08d}.png'
            step(index,path=path.as_posix(),width=width,height=height,samples=samples)
            with Image.open(path) as image:
                if image.format!='PNG' or image.size!=(width,height):
                    raise ValueError('Unexpected image format or size')
                image.load()
            files.append(path)
    finally:
        if step(None)!=initial['frame']:
            raise RuntimeError('Frame restoration not confirmed')
    output=None
    if video:
        output=root/'render.mp4'
        with output.open('xb') as f, av.open(f,mode='w',format='mp4') as container:
            stream=container.add_stream('libx264',rate=fps)
            stream.width,stream.height,stream.pix_fmt=width,height,'yuv420p'
            for file in files:
                with Image.open(file) as image:
                    for packet in stream.encode(av.VideoFrame.from_image(image.convert('RGB'))):
                        container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        with av.open(str(output)) as reader:
            if sum(1 for _ in reader.decode(video=0))!=len(files):
                raise ValueError('Decoded frame count differs')
    return dict(folder=str(root),frames=len(files),video=str(output) if video else None,
                restored_frame=initial['frame'])
