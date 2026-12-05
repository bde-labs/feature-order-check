"""Evaluate local Feature dependencies without executing Features."""
import json
import re
from .jsonc import InputError

KNOWN = set('''$schema additionalProperties appPort build capAdd containerEnv containerUser context customizations dockerComposeFile dockerFile features forwardPorts hostRequirements image init initializeCommand mounts name onCreateCommand otherPortsAttributes overrideCommand overrideFeatureInstallOrder portsAttributes postAttachCommand postCreateCommand postStartCommand privileged remoteEnv remoteUser runArgs runServices secrets securityOpt service shutdownAction updateContentCommand updateRemoteUserUID userEnvProbe waitFor workspaceFolder workspaceMount'''.split())
FOLD = dict(zip('АВЕКМНОРСТХаеорсухѕіјΑΒΕΖΗΙΚΜΝΟΡΤΥΧο', 'ABEKMHOPCTXaeopcyxsijABEZHIKMNOPTYXo'))
LOCAL = re.compile(r'\./[a-z0-9][a-z0-9_-]{0,63}')


def quote(value):
    return json.dumps(value, ensure_ascii=True)


def local(value):
    return LOCAL.fullmatch(value) is not None


def evaluate(document, loader):
    if not isinstance(document, dict):
        raise InputError('top-level value is not an object')
    features = document.get('features', {})
    if not isinstance(features, dict):
        raise InputError('features is not an object')
    override = document.get('overrideFeatureInstallOrder', [])
    if not isinstance(override, list) or any(not isinstance(x, str) for x in override):
        raise InputError('overrideFeatureInstallOrder is not an array of strings')
    findings = []

    def add(check, severity, message):
        findings.append({'check': check, 'severity': severity, 'message': message})

    for key in document:
        nonascii = list(dict.fromkeys(c for c in key if ord(c) >= 128))
        if nonascii:
            cps = ' '.join('U+{:04X}'.format(ord(c)) for c in nonascii)
            folded = ''.join(FOLD.get(c, c) for c in key)
            message = 'key {} has non-ASCII characters {}'.format(quote(key), cps)
            if folded in KNOWN:
                message += '; it looks like {}'.format(quote(folded))
            add('keys', 'error', message + ' and is ignored')
        elif key not in KNOWN:
            add('keys', 'warning', 'unknown top-level key {}'.format(quote(key)))

    nodes = {}
    pending_load = []
    for fid in features:
        if local(fid):
            pending_load.append(fid)
        else:
            add('graph', 'info', 'feature {} is not resolved offline; left out of the order'.format(quote(fid)))
    while pending_load:
        fid = pending_load.pop(0)
        if fid in nodes:
            continue
        try:
            feature = loader(fid)
        except (OSError, KeyError) as exc:
            raise InputError('cannot load feature {}: {}'.format(fid, exc)) from exc
        if not isinstance(feature, dict):
            raise InputError('feature {} is not an object'.format(fid))
        deps = feature.get('dependsOn', {})
        after = feature.get('installsAfter', [])
        if not isinstance(deps, dict):
            raise InputError('{} dependsOn is not an object'.format(fid))
        if not isinstance(after, list) or any(not isinstance(x, str) for x in after):
            raise InputError('{} installsAfter is not an array of strings'.format(fid))
        nodes[fid] = (list(deps), after)
        for dep in deps:
            if local(dep):
                pending_load.append(dep)
            else:
                add('graph', 'error', '{} dependsOn {}, which is not resolved offline; no order'.format(fid, quote(dep)))
    edges = {}
    for fid, (deps, after) in nodes.items():
        edges[fid] = set(d for d in deps if d in nodes)
        for target in after:
            if target in nodes:
                edges[fid].add(target)
            else:
                add('graph', 'info', '{} installsAfter {}, which is not in the install set; edge dropped'.format(fid, quote(target)))
    priorities = {}
    seen = set()
    for idx, fid in enumerate(override):
        if fid in seen:
            add('override-consistency', 'warning', 'override id {} is listed more than once; the first position is used'.format(quote(fid)))
        elif fid not in nodes:
            add('override-consistency', 'warning', 'override id {} is not in the install set; ignored'.format(quote(fid)))
        else:
            priorities[fid] = len(override) - idx
        seen.add(fid)
    rounds = []
    order = []
    remaining = set(nodes)
    graph_error = any(f['check'] == 'graph' and f['severity'] == 'error' for f in findings)
    if not graph_error:
        while remaining:
            candidates = sorted(fid for fid in remaining if not (edges[fid] & remaining))
            if not candidates:
                add('graph', 'error', 'circular dependency among {}; no order'.format(' '.join(sorted(remaining))))
                graph_error = True
                break
            highest = max(priorities.get(fid, 0) for fid in candidates)
            commit = [fid for fid in candidates if priorities.get(fid, 0) == highest]
            rounds.append({'round': len(rounds) + 1, 'candidates': [{'id': fid, 'priority': priorities.get(fid, 0)} for fid in candidates], 'commit': commit})
            order.extend(commit)
            remaining.difference_update(commit)
    if graph_error:
        order = None
    else:
        for a in priorities:
            reached = set()
            todo = list(edges[a])
            while todo:
                b = todo.pop()
                if b not in reached:
                    reached.add(b)
                    todo.extend(edges[b])
            for b in priorities:
                if priorities[a] > priorities[b] and b in reached:
                    add('override-consistency', 'warning', 'override lists {} before {}, but {} must install before {}; the spec says tools should fail here, and devcontainers/cli 0.91.0 installs {} first (measured Dec 1, 2026)'.format(a, b, b, a, b))
    severity_order = {'error': 0, 'warning': 1, 'info': 2}
    check_order = {'keys': 0, 'graph': 1, 'override-consistency': 2}
    findings.sort(key=lambda f: (check_order[f['check']], severity_order[f['severity']], f['message']))
    return {'rounds': rounds, 'order': order, 'findings': findings}
