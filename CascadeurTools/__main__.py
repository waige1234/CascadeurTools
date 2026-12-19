"""python -m CascadeurTools Scene.info --args '{...}' ; catalog/help are offline."""
import argparse
import json
import sys

from . import Bridge, catalog, help


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', nargs='?', default='catalog')
    parser.add_argument('--args', default='{}', help='JSON keyword arguments')
    parser.add_argument('--request', help='UTF-8 JSON request file (single operation or batch)')
    parser.add_argument('--module', help='Filter offline catalog by module')
    parser.add_argument('--query', default='', help='Filter offline catalog or help target')
    parser.add_argument('--details', action='store_true')
    parser.add_argument('--script', action='store_true', help='Print run_script expression without execution')
    parser.add_argument('--url', default='http://127.0.0.1:8765')
    parser.add_argument('--timeout', type=float, default=35)
    args = parser.parse_args()
    try:
        if args.request:
            with open(args.request, encoding='utf-8-sig') as f:
                request = json.load(f)
        else:
            request = {'op': args.operation, 'args': json.loads(args.args)}
        if args.script:
            print(Bridge.script(request))
            return 0
        if args.operation == 'catalog' and not args.request:
            result = catalog(args.module, args.query, args.details)
        elif args.operation == 'help' and not args.request:
            result = help(args.query)
        elif args.operation == 'health' and not args.request:
            result = Bridge.health(args.url)
        else:
            result = Bridge.run(request, args.url, args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 1 if isinstance(result, dict) and result.get('ok') is False else 0
    except Exception as exc:
        print(json.dumps({'ok': False, 'type': type(exc).__name__, 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
