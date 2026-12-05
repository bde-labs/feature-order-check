"""Command line entry point."""
import argparse
import json
import os
import sys
from .evaluator import evaluate
from .jsonc import InputError, read_jsonc


def main():
    parser = argparse.ArgumentParser(description='Predict local Feature install order.')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('files', nargs='+')
    args = parser.parse_args()
    reports = []
    status = 0
    for path in args.files:
        report = {'file': path, 'error': None, 'rounds': [], 'order': None, 'order_instances': None, 'findings': []}
        try:
            def load_file(filename):
                try:
                    with open(filename, 'rb') as stream:
                        return read_jsonc(stream.read())
                except OSError as exc:
                    raise InputError('cannot read {}: {}'.format(filename, exc)) from exc
            def loader(fid):
                try:
                    return load_file(os.path.join(os.path.dirname(path), fid[2:], 'devcontainer-feature.json'))
                except InputError as exc:
                    raise InputError('feature {}: {}'.format(fid, exc)) from exc
            report.update(evaluate(load_file(path), loader))
            if any(f['severity'] == 'error' for f in report['findings']):
                status = max(status, 1)
        except InputError as exc:
            report['error'] = str(exc)
            status = 2
        reports.append(report)
    if args.json:
        print(json.dumps(reports, indent=2, sort_keys=True))
    else:
        for report in reports:
            path = report['file']
            if report['error'] is not None:
                print('{}: input error: {}'.format(path, report['error']), file=sys.stderr)
                continue
            for item in report['rounds']:
                candidates = ' '.join('{}({})'.format(c['id'], c['priority']) for c in item['candidates'])
                print('{} round {}: candidates {}; commit {}'.format(path, item['round'], candidates, ' '.join(item['commit'])))
            order = report['order']
            print('{} order: {}'.format(path, 'none' if order is None else ' '.join(order) if order else '(empty)'))
            for finding in report['findings']:
                print('{} {} {}: {}'.format(path, finding['check'], finding['severity'], finding['message']))
    return status


if __name__ == '__main__':
    sys.exit(main())
