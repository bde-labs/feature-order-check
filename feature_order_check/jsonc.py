"""Strict JSON with comments and trailing commas."""
import json


class InputError(Exception):
    """An input cannot be evaluated."""


def read_jsonc(data):
    try:
        source = data.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise InputError('invalid UTF-8: {}'.format(exc)) from exc
    out = []
    i = 0
    quoted = False
    while i < len(source):
        c = source[i]
        if quoted:
            out.append(c)
            if c == '\\' and i + 1 < len(source):
                i += 1
                out.append(source[i])
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
            out.append(c)
        elif source[i:i + 2] == '//':
            i += 2
            while i < len(source) and source[i] not in '\r\n':
                i += 1
            continue
        elif source[i:i + 2] == '/*':
            end = source.find('*/', i + 2)
            if end < 0:
                raise InputError('unterminated block comment')
            out.append(' ')
            i = end + 2
            continue
        else:
            out.append(c)
        i += 1
    source = ''.join(out)
    out = []
    quoted = False
    i = 0
    while i < len(source):
        c = source[i]
        if quoted:
            out.append(c)
            if c == '\\' and i + 1 < len(source):
                i += 1
                out.append(source[i])
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
            out.append(c)
        elif c == ',':
            j = i + 1
            while j < len(source) and source[j] in ' \t\r\n':
                j += 1
            previous = next((x for x in reversed(out) if x not in ' \t\r\n'), '')
            if j >= len(source) or source[j] not in '}]' or previous in ('', '[', '{', ','):
                out.append(c)
        else:
            out.append(c)
        i += 1

    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise InputError('duplicate key {}'.format(json.dumps(key, ensure_ascii=True)))
            result[key] = value
        return result

    def constant(value):
        raise InputError('invalid constant {}'.format(value))

    try:
        return json.loads(''.join(out), object_pairs_hook=pairs, parse_constant=constant)
    except (ValueError, RecursionError) as exc:
        raise InputError('invalid JSONC: {}'.format(exc)) from exc
