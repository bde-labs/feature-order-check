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


def normalize_options(raw_options, metadata_options):
    if raw_options is True:
        normalized = {}
    elif isinstance(raw_options, str):
        normalized = {'version': raw_options}
    elif isinstance(raw_options, dict):
        normalized = dict(raw_options)
    else:
        return raw_options
    if isinstance(metadata_options, dict):
        for name, spec in metadata_options.items():
            if name not in normalized and isinstance(spec, dict) and 'default' in spec:
                normalized[name] = spec['default']
    return normalized


def _option_value_key(value):
    if isinstance(value, str):
        return (0, value)
    if isinstance(value, bool):
        return (1, 'true' if value else 'false')
    if isinstance(value, (int, float)):
        return (2, str(value))
    return (3, json.dumps(value, sort_keys=True, separators=(',', ':')))


def explicit_option_count(raw_options):
    if raw_options is True:
        return 0
    if isinstance(raw_options, str):
        return 1
    if isinstance(raw_options, dict):
        return len(raw_options)
    return 0


def option_sort_key(normalized, explicit_count=0):
    if isinstance(normalized, dict):
        keys = tuple(sorted(normalized))
        values = tuple(_option_value_key(normalized[k]) for k in keys)
        return (0, -explicit_count, keys, values)
    return (1, -explicit_count, json.dumps(normalized, sort_keys=True, separators=(',', ':')))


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

    metadata = {}

    def load_metadata(fid):
        if fid in metadata:
            return metadata[fid]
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
        for dep, dep_raw_options in deps.items():
            if dep_raw_options is False:
                continue
            if not local(dep):
                add('graph', 'error', '{} dependsOn {}, which is not resolved offline; no order'.format(fid, quote(dep)))
        info = (deps, after, feature.get('options'))
        metadata[fid] = info
        return info

    instances = {}
    instance_options = {}
    instance_explicit_counts = {}
    next_occ = 0
    pending_load = []
    for fid, raw_options in features.items():
        if raw_options is False:
            continue
        if local(fid):
            inst_key = (fid, next_occ)
            next_occ += 1
            pending_load.append((inst_key, raw_options, {fid: inst_key}))
        else:
            add('graph', 'info', 'feature {} is not resolved offline; left out of the order'.format(quote(fid)))
    while pending_load:
        inst_key, raw_options, ancestors = pending_load.pop(0)
        fid = inst_key[0]
        deps, _, opt_schema = load_metadata(fid)
        instance_explicit_counts[inst_key] = explicit_option_count(raw_options)
        instance_options[inst_key] = normalize_options(raw_options, opt_schema)
        local_dep_keys = []
        for dep, dep_raw_options in deps.items():
            if dep_raw_options is False:
                continue
            if local(dep):
                load_metadata(dep)
                if dep in ancestors:
                    local_dep_keys.append(ancestors[dep])
                else:
                    dep_key = (dep, next_occ)
                    next_occ += 1
                    local_dep_keys.append(dep_key)
                    next_ancestors = dict(ancestors)
                    next_ancestors[dep] = dep_key
                    pending_load.append((dep_key, dep_raw_options, next_ancestors))
        instances[inst_key] = local_dep_keys

    instances_by_fid = {}
    for inst_key in instances:
        instances_by_fid.setdefault(inst_key[0], set()).add(inst_key)

    edges = {}
    reported_dropped = set()
    for inst_key, dep_keys in instances.items():
        fid = inst_key[0]
        _, after, _ = metadata[fid]
        edges[inst_key] = set(d for d in dep_keys if d in instances)
        for target in after:
            if target in instances_by_fid:
                edges[inst_key].update(instances_by_fid[target])
            elif (fid, target) not in reported_dropped:
                reported_dropped.add((fid, target))
                add('graph', 'info', '{} installsAfter {}, which is not in the install set; edge dropped'.format(fid, quote(target)))
    priorities = {}
    seen = set()
    for idx, fid in enumerate(override):
        if fid in seen:
            add('override-consistency', 'warning', 'override id {} is listed more than once; the first position is used'.format(quote(fid)))
        elif fid not in instances_by_fid:
            add('override-consistency', 'warning', 'override id {} is not in the install set; ignored'.format(quote(fid)))
        else:
            priorities[fid] = len(override) - idx
        seen.add(fid)
    rounds = []
    order = []
    order_instances = []
    remaining = set(instances)
    graph_error = any(f['check'] == 'graph' and f['severity'] == 'error' for f in findings)
    if not graph_error:
        while remaining:
            candidates = sorted(
                (inst_key for inst_key in remaining if not (edges[inst_key] & remaining)),
                key=lambda k: (k[0], option_sort_key(instance_options[k], instance_explicit_counts[k]), k[1]),
            )
            if not candidates:
                cycle_fids = sorted({inst_key[0] for inst_key in remaining})
                add('graph', 'error', 'circular dependency among {}; no order'.format(' '.join(cycle_fids)))
                graph_error = True
                break
            highest = max(priorities.get(inst_key[0], 0) for inst_key in candidates)
            commit = [inst_key for inst_key in candidates if priorities.get(inst_key[0], 0) == highest]
            rounds.append({
                'round': len(rounds) + 1,
                'candidates': [
                    {'id': inst_key[0], 'priority': priorities.get(inst_key[0], 0), 'options': instance_options[inst_key]}
                    for inst_key in candidates
                ],
                'commit': [inst_key[0] for inst_key in commit],
                'commit_instances': [
                    {'id': inst_key[0], 'options': instance_options[inst_key]}
                    for inst_key in commit
                ],
            })
            order.extend(inst_key[0] for inst_key in commit)
            order_instances.extend({'id': inst_key[0], 'options': instance_options[inst_key]} for inst_key in commit)
            remaining.difference_update(commit)
    if graph_error:
        order = None
        order_instances = None
    else:
        for a in priorities:
            reached_fids = set()
            visited = set()
            todo = list(instances_by_fid[a])
            while todo:
                cur = todo.pop()
                for nxt in edges[cur]:
                    if nxt not in visited:
                        visited.add(nxt)
                        reached_fids.add(nxt[0])
                        todo.append(nxt)
            for b in priorities:
                if priorities[a] > priorities[b] and b in reached_fids:
                    add('override-consistency', 'warning', 'override lists {} before {}, but {} must install before {}; the spec says tools should fail here, and devcontainers/cli 0.91.0 installs {} first (measured Dec 1, 2026)'.format(a, b, b, a, b))
    severity_order = {'error': 0, 'warning': 1, 'info': 2}
    check_order = {'keys': 0, 'graph': 1, 'override-consistency': 2}
    findings.sort(key=lambda f: (check_order[f['check']], severity_order[f['severity']], f['message']))
    return {'rounds': rounds, 'order': order, 'order_instances': order_instances, 'findings': findings}
