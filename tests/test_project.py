import json
import subprocess
import sys
import unittest
from pathlib import Path

from feature_order_check.evaluator import evaluate
from feature_order_check.jsonc import InputError, read_jsonc

ROOT = Path(__file__).resolve().parent.parent
FA, FB, FC = './fa', './fb', './fc'
REMOTE = 'example.invalid/features/tool:1'


class EvaluatorTests(unittest.TestCase):
    def setUp(self):
        self.data = {FA: {'installsAfter': [FB]}, FB: {}, FC: {}}

    def run_case(self, features=(FA, FB, FC), override=None, extra=None):
        doc = {'features': dict.fromkeys(features, {})}
        if override is not None:
            doc['overrideFeatureInstallOrder'] = override
        doc.update(extra or {})
        return evaluate(doc, self.data.__getitem__)

    def assert_order(self, report, order, commits):
        self.assertEqual(report['order'], order)
        self.assertEqual([r['commit'] for r in report['rounds']], commits)

    def messages(self, report):
        return [f['message'] for f in report['findings']]

    def test_no_override_rounds_and_order(self):
        r = self.run_case()
        self.assert_order(r, [FB, FC, FA], [[FB, FC], [FA]])
        self.assertEqual(r['rounds'][0]['candidates'], [{'id': FB, 'priority': 0, 'options': {}}, {'id': FC, 'priority': 0, 'options': {}}])
        self.assertEqual(r['findings'], [])

    def test_override_full_priorities(self):
        r = self.run_case(override=[FC, FB, FA])
        self.assert_order(r, [FC, FB, FA], [[FC], [FB], [FA]])
        self.assertEqual(r['rounds'][0]['candidates'], [{'id': FB, 'priority': 2, 'options': {}}, {'id': FC, 'priority': 3, 'options': {}}])

    def test_override_contradiction_warning(self):
        r = self.run_case(override=[FA, FB])
        self.assert_order(r, [FB, FA, FC], [[FB], [FA], [FC]])
        self.assertEqual(self.messages(r), ['override lists ./fa before ./fb, but ./fb must install before ./fa; the spec says tools should fail here, and devcontainers/cli 0.91.0 installs ./fb first (measured Dec 1, 2026)'])

    def test_override_id_not_in_set_warning(self):
        r = self.run_case((FA, FB), [FC])
        self.assert_order(r, [FB, FA], [[FB], [FA]])
        self.assertEqual(self.messages(r), ['override id "./fc" is not in the install set; ignored'])

    def test_override_duplicate_id_warning(self):
        r = self.run_case(override=[FC, FB, FC])
        self.assert_order(r, [FC, FB, FA], [[FC], [FB], [FA]])
        self.assertEqual(self.messages(r), ['override id "./fc" is listed more than once; the first position is used'])

    def test_override_transitive_contradiction_warning(self):
        self.data[FC] = {'dependsOn': {FA: {}}}
        r = self.run_case((FC, FB), [FC, FB])
        self.assert_order(r, [FB, FA, FC], [[FB], [FA], [FC]])
        self.assertIn('override lists ./fc before ./fb, but ./fb must install before ./fc', self.messages(r)[0])

    def test_soft_edge_dropped_info(self):
        r = self.run_case((FA,))
        self.assert_order(r, [FA], [[FA]])
        self.assertEqual(self.messages(r), ['./fa installsAfter "./fb", which is not in the install set; edge dropped'])

    def test_depends_on_closure(self):
        self.data[FC] = {'dependsOn': {FA: {}}}
        r = self.run_case((FC, FB))
        self.assert_order(r, [FB, FA, FC], [[FB], [FA], [FC]])
        self.assertEqual(r['findings'], [])
        r = self.run_case((FC,))
        self.assert_order(r, [FA, FC], [[FA], [FC]])
        self.assertEqual(len(r['findings']), 1)

    def test_distinct_local_feature_options_preserve_both_installations(self):
        loads = []
        data = {
            FA: {'dependsOn': {FB: {'version': '1'}}},
            FB: {'installsAfter': [FC]},
        }

        def loader(fid):
            loads.append(fid)
            return data[fid]

        doc = {'features': {FA: {}, FB: {'version': '2'}}}
        r = evaluate(doc, loader)
        self.assert_order(r, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r['rounds'][0]['candidates'],
            [
                {'id': FB, 'priority': 0, 'options': {'version': '1'}},
                {'id': FB, 'priority': 0, 'options': {'version': '2'}},
            ],
        )
        self.assertEqual(
            r['rounds'][0]['commit_instances'],
            [
                {'id': FB, 'options': {'version': '1'}},
                {'id': FB, 'options': {'version': '2'}},
            ],
        )
        self.assertEqual(
            r['order_instances'],
            [
                {'id': FB, 'options': {'version': '1'}},
                {'id': FB, 'options': {'version': '2'}},
                {'id': FA, 'options': {}},
            ],
        )
        self.assertEqual(loads.count(FB), 1)
        self.assertEqual(self.messages(r), ['./fb installsAfter "./fc", which is not in the install set; edge dropped'])

    def test_round_stable_sort_uses_normalized_options_with_defaults(self):
        data = {
            FA: {'dependsOn': {FB: '1'}},
            FB: {'options': {'version': {'type': 'string', 'default': '2'}}},
        }
        # Top-level ./fb uses default version "2" and is discovered before FA's dependsOn ./fb ("1").
        # Round Stable Sort must place version "1" before version "2".
        r = evaluate({'features': {FB: {}, FA: {}}}, data.__getitem__)
        self.assert_order(r, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r['order_instances'],
            [
                {'id': FB, 'options': {'version': '1'}},
                {'id': FB, 'options': {'version': '2'}},
                {'id': FA, 'options': {}},
            ],
        )

    def test_round_stable_sort_orders_by_explicit_option_count_descending(self):
        # Without metadata defaults, explicit options must sort before empty {}.
        data_no_default = {
            FA: {'dependsOn': {FB: {'version': '1'}}},
            FB: {},
        }
        r = evaluate({'features': {FA: {}, FB: {}}}, data_no_default.__getitem__)
        self.assert_order(r, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r['order_instances'],
            [
                {'id': FB, 'options': {'version': '1'}},
                {'id': FB, 'options': {}},
                {'id': FA, 'options': {}},
            ],
        )

        # Explicit option count is measured before applying metadata defaults.
        data_with_default = {
            FA: {'dependsOn': {FB: {}}},
            FB: {'options': {'version': {'type': 'string', 'default': '1'}}},
        }
        r2 = evaluate({'features': {FA: {}, FB: {'version': '2'}}}, data_with_default.__getitem__)
        self.assert_order(r2, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r2['order_instances'],
            [
                {'id': FB, 'options': {'version': '2'}},
                {'id': FB, 'options': {'version': '1'}},
                {'id': FA, 'options': {}},
            ],
        )

    def test_round_stable_sort_compares_all_option_keys_before_values(self):
        # Equal explicit option counts must compare sorted option keys before values.
        data = {
            FA: {'dependsOn': {FB: {'a': 'z', 'b': 'a'}}},
            FB: {},
        }
        r = evaluate({'features': {FB: {'a': 'a', 'c': 'a'}, FA: {}}}, data.__getitem__)
        self.assert_order(r, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r['order_instances'],
            [
                {'id': FB, 'options': {'a': 'z', 'b': 'a'}},
                {'id': FB, 'options': {'a': 'a', 'c': 'a'}},
                {'id': FA, 'options': {}},
            ],
        )

        # When sorted option keys match, compare corresponding option values in key order.
        data_same_keys = {
            FA: {'dependsOn': {FB: {'a': 'a', 'b': 'z'}}},
            FB: {},
        }
        r2 = evaluate({'features': {FB: {'a': 'b', 'b': 'a'}, FA: {}}}, data_same_keys.__getitem__)
        self.assert_order(r2, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(
            r2['order_instances'],
            [
                {'id': FB, 'options': {'a': 'a', 'b': 'z'}},
                {'id': FB, 'options': {'a': 'b', 'b': 'a'}},
                {'id': FA, 'options': {}},
            ],
        )

    def test_local_feature_occurrences_are_never_deduplicated(self):
        data = {
            FA: {'dependsOn': {FB: {'version': '1'}}},
            FB: {'options': {'version': {'type': 'string', 'default': '1'}}},
            FC: {'dependsOn': {FB: {'version': '1'}}},
        }
        # Two features depending on the same local feature with identical options
        # each install their own unique local occurrence per Feature Equality.
        r_diamond = evaluate({'features': {FA: {}, FC: {}}}, data.__getitem__)
        self.assert_order(r_diamond, [FB, FB, FA, FC], [[FB, FB], [FA, FC]])
        r_default = evaluate({'features': {FA: {}, FB: {}}}, data.__getitem__)
        self.assert_order(r_default, [FB, FB, FA], [[FB, FB], [FA]])
        r_true = evaluate({'features': {FA: {}, FB: True}}, data.__getitem__)
        self.assert_order(r_true, [FB, FB, FA], [[FB, FB], [FA]])
        r_shorthand = evaluate({'features': {FA: {}, FB: '1'}}, data.__getitem__)
        self.assert_order(r_shorthand, [FB, FB, FA], [[FB, FB], [FA]])
        r_different = evaluate({'features': {FA: {}, FB: '2'}}, data.__getitem__)
        self.assert_order(r_different, [FB, FB, FA], [[FB, FB], [FA]])

    def test_boolean_shorthand_true_keeps_separate_occurrence_and_false_omits_direct_instance(self):
        data = {
            FA: {'dependsOn': {FB: {}}},
            FB: {},
            FC: {},
        }
        r_true = evaluate({'features': {FA: {}, FB: True}}, data.__getitem__)
        self.assert_order(r_true, [FB, FB, FA], [[FB, FB], [FA]])
        self.assertEqual(r_true['findings'], [])

        r_false_unused = evaluate({'features': {FB: True, FC: False, REMOTE: False}}, data.__getitem__)
        self.assert_order(r_false_unused, [FB], [[FB]])
        self.assertEqual(r_false_unused['findings'], [])

        r_false_dep = evaluate({'features': {FA: {}, FB: False}}, data.__getitem__)
        self.assert_order(r_false_dep, [FB, FA], [[FB], [FA]])
        self.assertEqual(r_false_dep['findings'], [])

    def test_multi_instance_override_and_self_cycle_with_different_options(self):
        data = {
            FA: {'dependsOn': {FB: {'version': '1'}}},
            FB: {},
            FC: {'installsAfter': [FB]},
        }
        r = evaluate(
            {'features': {FA: {}, FB: {'version': '2'}, FC: {}}, 'overrideFeatureInstallOrder': [FA, FB]},
            data.__getitem__,
        )
        self.assert_order(r, [FB, FB, FA, FC], [[FB, FB], [FA], [FC]])
        self.assertEqual(len(r['findings']), 1)
        self.assertIn('override lists ./fa before ./fb, but ./fb must install before ./fa', self.messages(r)[0])

        cycle_data = {FA: {'dependsOn': {FA: {'version': '2'}}}}
        r_cycle = evaluate({'features': {FA: {'version': '1'}}}, cycle_data.__getitem__)
        self.assertIsNone(r_cycle['order'])
        self.assertEqual(self.messages(r_cycle), ['circular dependency among ./fa; no order'])

    def test_cycle_depends_on_error(self):
        self.data[FA] = {'dependsOn': {FB: {}}}
        self.data[FB] = {'dependsOn': {FA: {}}}
        r = self.run_case((FA,))
        self.assertIsNone(r['order'])
        self.assertEqual(self.messages(r), ['circular dependency among ./fa ./fb; no order'])

    def test_cycle_installs_after_error(self):
        self.data[FB] = {'installsAfter': [FA]}
        r = self.run_case((FA, FB))
        self.assertIsNone(r['order'])
        self.assertEqual(self.messages(r), ['circular dependency among ./fa ./fb; no order'])

    def test_self_dependency_cycle_error(self):
        self.data[FA] = {'dependsOn': {FA: {}}}
        r = self.run_case((FA,))
        self.assertIsNone(r['order'])
        self.assertEqual(self.messages(r), ['circular dependency among ./fa; no order'])

    def test_remote_depends_on_error_no_order(self):
        self.data[FA] = {'dependsOn': {'example.invalid/x:1': {}}}
        r = self.run_case((FA,))
        self.assertIsNone(r['order'])
        self.assertEqual(self.messages(r), ['./fa dependsOn "example.invalid/x:1", which is not resolved offline; no order'])

    def test_remote_user_feature_info(self):
        r = self.run_case((FB, REMOTE))
        self.assert_order(r, [FB], [[FB]])
        self.assertEqual(self.messages(r), ['feature "example.invalid/features/tool:1" is not resolved offline; left out of the order'])

    def test_non_local_id_shapes_info(self):
        ids = ['./Fa', '../fa', './a/b', './', './fa\n']
        r = self.run_case(ids)
        self.assertEqual(r['order'], [])
        self.assertEqual(self.messages(r), ['feature {} is not resolved offline; left out of the order'.format(json.dumps(x)) for x in sorted(ids)])

    def test_lookalike_key_error_and_order_unchanged(self):
        r = self.run_case(extra={'overrideFeatureInstallОrder': [FC, FB, FA]})
        self.assertEqual(r['order'], [FB, FC, FA])
        self.assertEqual(self.messages(r), ['key "overrideFeatureInstall\\u041erder" has non-ASCII characters U+041E; it looks like "overrideFeatureInstallOrder" and is ignored'])

    def test_non_ascii_key_without_known_fold(self):
        r = self.run_case(extra={'naïve': 1})
        self.assertEqual(self.messages(r), ['key "na\\u00efve" has non-ASCII characters U+00EF and is ignored'])

    def test_unknown_ascii_key_warning(self):
        r = self.run_case(extra={'overrideFeatureInstallorder': []})
        self.assertEqual(self.messages(r), ['unknown top-level key "overrideFeatureInstallorder"'])

    def test_empty_document_order_empty(self):
        r = evaluate({}, self.data.__getitem__)
        self.assertEqual(r, {'rounds': [], 'order': [], 'order_instances': [], 'findings': []})

    def test_input_type_errors(self):
        cases = [(None, {}), ({'features': []}, {}), ({'overrideFeatureInstallOrder': [1]}, {}), ({'features': {FA: {}}}, {FA: []}), ({'features': {FA: {}}}, {FA: {'dependsOn': []}}), ({'features': {FA: {}}}, {FA: {'installsAfter': [1]}}), ({'features': {FA: {}}}, {})]
        for doc, data in cases:
            with self.subTest(doc=doc, data=data), self.assertRaises(InputError):
                evaluate(doc, data.__getitem__)

    def test_findings_sort_order(self):
        r = self.run_case((FA, FB, REMOTE), [FC, FB, FB], {'zeta': 1, 'overrideFeatureInstallОrder': [], 'alpha': 1})
        self.assertEqual(r['order'], [FB, FA])
        self.assertEqual([(f['check'], f['severity']) for f in r['findings']], [('keys', 'error'), ('keys', 'warning'), ('keys', 'warning'), ('graph', 'info'), ('override-consistency', 'warning'), ('override-consistency', 'warning')])
        self.assertEqual(self.messages(r)[1:3], ['unknown top-level key "alpha"', 'unknown top-level key "zeta"'])
        self.assertEqual(self.messages(r)[-2:], ['override id "./fb" is listed more than once; the first position is used', 'override id "./fc" is not in the install set; ignored'])

    def test_jsonc_comments_and_trailing_commas(self):
        self.assertEqual(read_jsonc(b'// c\n{"a": [1, 2,], /* x */ "b": "//not a comment",}\n'), {'a': [1, 2], 'b': '//not a comment'})
        self.assertEqual(read_jsonc(b'{"a": "x\\"//y"}'), {'a': 'x"//y'})

    def test_jsonc_rejects(self):
        for value in (b'[,]', b'{,}', b'[1,,]', b'{"a":1,"a":2}', b'{"x":{"a":1,"a":2}}', b'{"a": NaN}', b'{"a": Infinity}', b'{"a": "\xff"}', b'{ /* x', b'{"a" 1}'):
            with self.subTest(value=value), self.assertRaises(InputError):
                read_jsonc(value)

    def test_jsonc_bom_accepted(self):
        self.assertEqual(read_jsonc(b'\xef\xbb\xbf{"a": 1}'), {'a': 1})


class CLITests(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-m', 'feature_order_check', *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def assert_cli(self, name, code, output):
        result = self.cli('samples/' + name + '.json')
        self.assertEqual(result.returncode, code)
        self.assertEqual(result.stdout.decode('ascii'), output)
        self.assertEqual(result.stderr, b'')

    def test_cli_valid_sample(self):
        self.assert_cli('valid', 0, 'samples/valid.json round 1: candidates ./fb(0) ./fc(0); commit ./fb ./fc\nsamples/valid.json round 2: candidates ./fa(0); commit ./fa\nsamples/valid.json order: ./fb ./fc ./fa\nsamples/valid.json graph info: feature "example.invalid/features/tool:1" is not resolved offline; left out of the order\n')

    def test_cli_fail_lookalike_sample(self):
        self.assert_cli('fail-lookalike', 1, 'samples/fail-lookalike.json round 1: candidates ./fb(0) ./fc(0); commit ./fb ./fc\nsamples/fail-lookalike.json round 2: candidates ./fa(0); commit ./fa\nsamples/fail-lookalike.json order: ./fb ./fc ./fa\nsamples/fail-lookalike.json keys error: key "overrideFeatureInstall\\u041erder" has non-ASCII characters U+041E; it looks like "overrideFeatureInstallOrder" and is ignored\n')

    def test_cli_fail_cycle_sample(self):
        self.assert_cli('fail-cycle', 1, 'samples/fail-cycle.json order: none\nsamples/fail-cycle.json graph error: circular dependency among ./ca ./cb; no order\n')

    def test_cli_fail_remote_dep_sample(self):
        self.assert_cli('fail-remote-dep', 1, 'samples/fail-remote-dep.json order: none\nsamples/fail-remote-dep.json graph error: ./rd dependsOn "example.invalid/features/base:1", which is not resolved offline; no order\n')

    def test_cli_bad_jsonc_exit_2(self):
        r = self.cli('samples/bad-jsonc.json')
        self.assertEqual((r.returncode, r.stdout), (2, b''))
        self.assertTrue(r.stderr.startswith(b'samples/bad-jsonc.json: input error: '))

    def test_cli_missing_feature_exit_2(self):
        r = self.cli('samples/missing-feature.json')
        self.assertEqual((r.returncode, r.stdout), (2, b''))
        self.assertTrue(r.stderr.startswith(b'samples/missing-feature.json: input error: '))
        self.assertIn(b'./nofeature', r.stderr)

    def test_cli_multiple_files_exit_precedence(self):
        valid = self.cli('samples/valid.json')
        cycle = self.cli('samples/fail-cycle.json')
        missing = self.cli('samples/missing-feature.json')
        r = self.cli('samples/valid.json', 'samples/fail-cycle.json')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, valid.stdout + cycle.stdout, b''))
        r = self.cli('samples/valid.json', 'samples/missing-feature.json')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, valid.stdout, missing.stderr))

    def test_cli_json_output(self):
        r = self.cli('--json', 'samples/fail-cycle.json', 'samples/bad-jsonc.json')
        self.assertEqual((r.returncode, r.stderr), (2, b''))
        reports = json.loads(r.stdout)
        self.assertEqual(reports[0], {'file': 'samples/fail-cycle.json', 'error': None, 'rounds': [], 'order': None, 'order_instances': None, 'findings': [{'check': 'graph', 'severity': 'error', 'message': 'circular dependency among ./ca ./cb; no order'}]})
        self.assertTrue(reports[1]['error'])
        self.assertEqual((reports[1]['rounds'], reports[1]['order'], reports[1]['order_instances'], reports[1]['findings']), ([], None, None, []))

    def test_cli_no_arguments_exit_2(self):
        self.assertEqual(self.cli().returncode, 2)

    def test_cli_output_is_ascii(self):
        for name in ('valid', 'fail-lookalike', 'fail-cycle', 'fail-remote-dep', 'bad-jsonc', 'missing-feature'):
            with self.subTest(name=name):
                self.assertTrue(all(c < 128 for c in self.cli('samples/' + name + '.json').stdout))
