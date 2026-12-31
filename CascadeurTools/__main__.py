"""python -m CascadeurTools Scene.info --args '{...}' ; catalog/help are offline."""
import argparse
import json
import math
import sys

from . import Bridge, _loads, catalog, help, validate


def _failed(result):
    """Distinguish a successful dispatch from an explicit failure receipt."""
    if not isinstance(result, dict):
        return False
    if result.get('ok') is False or result.get('status') in (
            'failed', 'blocked', 'cancelled', 'timeout', 'stopped', 'error',
            'partial', 'unmet', 'exceeded', 'not_improved', 'license_blocked'):
        return True
    # Only follow the batch envelope, never historical data or arbitrary fields.
    return (result.get('atomic') is False and isinstance(result.get('results'), list)
            and any(isinstance(row, dict) and 'op' in row and _failed(row.get('result'))
                    for row in result['results']))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('operation', nargs='?', help='catalog (default), help, health or Module.function')
    parser.add_argument('--args', help='JSON keyword arguments')
    parser.add_argument('--request', help='UTF-8 JSON request file (single operation or batch)')
    parser.add_argument('--module', help='Filter offline catalog by module')
    parser.add_argument('--query', default='', help='Filter offline catalog or help target')
    view = parser.add_mutually_exclusive_group()
    view.add_argument('--details', action='store_true')
    view.add_argument('--names-only', action='store_true', help='List matching operation names only')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--script', action='store_true', help='Print run_script expression without execution')
    mode.add_argument('--validate', action='store_true', help='Check a request offline without execution')
    parser.add_argument('--compact', action='store_true', help='Print JSON without optional whitespace')
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    parser.add_argument('--timeout', type=float, help='Seconds (health 5, operation 35)')
    args = parser.parse_args()
    try:
        if args.request is not None and (args.operation is not None or args.args is not None):
            raise ValueError('Use --request alone or provide an operation with optional --args')
        operation = args.operation if args.request is not None else args.operation or 'catalog'
        if operation != 'catalog' and (args.module is not None or args.names_only or args.details):
            raise ValueError('Only catalog accepts --module, --names-only or --details')
        if operation not in ('catalog', 'help') and args.query:
            raise ValueError('Only catalog and help accept --query')
        if operation in ('catalog', 'help', 'health') and (
                args.args is not None or args.script or args.validate):
            raise ValueError('Provide Module.function or --request for these options')
        if args.timeout is not None and (not math.isfinite(args.timeout) or args.timeout <= 0):
            raise ValueError('Expected a positive finite timeout')
        if operation == 'catalog':
            result = catalog(args.module, args.query, args.details, names_only=args.names_only)
        elif operation == 'help':
            result = help(args.query)
        elif operation == 'health':
            result = Bridge.health(args.url, timeout=args.timeout or 5)
        else:
            if args.request is not None:
                with open(args.request, encoding='utf-8-sig') as f:
                    request = _loads(f.read())
                if not isinstance(request, dict):
                    raise ValueError('Expected a JSON request object')
            else:
                request = {'op': operation, 'args': {} if args.args is None else _loads(args.args)}
            if args.script:
                print(Bridge.script(request))
                return 0
            result = validate(request) if args.validate else Bridge.run(request, args.url, args.timeout or 35)
        formatting = dict(separators=(',', ':')) if args.compact else dict(indent=2)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, **formatting))
        return int(_failed(result))
    except Exception as exc:
        print(json.dumps({'ok': False, 'type': type(exc).__name__, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
