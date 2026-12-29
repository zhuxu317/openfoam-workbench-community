from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from core import harness_context as harness
from core.harness_schema import ConfigurationHarness, ConfigurationRule


def rule(rule_id='TEST-INPUT', **changes):
    return {
        'rule_id': rule_id, 'layer': 'physics', 'module': 'test', 'requirement': 'conditional',
        'severity': 'error', 'check': {'operation': 'required', 'field': 'parameters.flow', 'unit': 'kg/s'},
        'rationale': 'An explicit flow is required.', 'question': 'What is the flow?',
        'evidence': [{'kind': 'test', 'reference': 'tests/test_configuration_rules.py', 'status': 'tested'}],
        **changes,
    }


def pack(*rules, name='test-pack'):
    return {'schema_version': 1, 'harness_id': name, 'version': '0.1.0', 'rules': list(rules)}


class ConfigurationRuleTests(unittest.TestCase):
    def test_inventory_validated_and_has_no_scenario_numbers(self):
        rows, errors = harness.configuration_harness_inventory()
        self.assertEqual([], errors)
        self.assertEqual(1, len(rows))
        data = json.dumps(rows)
        for number in ('90000', '22.5', '14.2', '15.0', '30.0'):
            self.assertNotIn(number, data)
        self.assertEqual({'base', 'physics', 'solver'}, {rule['layer'] for rule in rows[0]['rules']})

    def test_required_rule_cannot_supply_example_default(self):
        with self.assertRaises(ValidationError):
            ConfigurationRule.model_validate(rule(check={'operation': 'required', 'field': 'flow', 'expected': .1}))
        with self.assertRaises(ValidationError):
            ConfigurationRule.model_validate(rule(default=.1))

    def test_missing_null_and_known_zero_do_not_get_defaults(self):
        for parameters in ({}, {'flow': {'status': 'unknown', 'value': None, 'unit': 'kg/s'}}):
            result = harness.compose_configuration_rules([pack(rule())], {'parameters': parameters})
            self.assertEqual('needs_input', result['status'])
            self.assertEqual('missing_input', result['findings'][0]['code'])
        original = {'parameters': {'flow': {'status': 'user', 'value': 0, 'unit': 'kg/s'}}}
        context = deepcopy(original)
        result = harness.compose_configuration_rules([pack(rule())], context)
        self.assertEqual('rules_satisfied', result['status'])
        self.assertFalse(result['qualified_to_run'])
        self.assertEqual(original, context)

    def test_unit_and_example_origin_are_not_erased(self):
        context = {'parameters': {'flow': {'status': 'example', 'value': .1, 'unit': 'kg/s'}}}
        result = harness.compose_configuration_rules([pack(rule())], context)
        self.assertEqual('example_input', result['findings'][0]['code'])
        context['parameters']['flow']['unit'] = 'g/s'
        result = harness.compose_configuration_rules([pack(rule())], context)
        self.assertEqual('unit_mismatch', result['findings'][0]['code'])
        self.assertEqual('g/s', context['parameters']['flow']['unit'])

    def test_applicability_unknown_is_not_pass_and_false_is_not_missing(self):
        definition = pack(rule(applies_when={'physics.droplets': True}))
        unknown = harness.compose_configuration_rules([definition], {})
        self.assertEqual('needs_clarification', unknown['status'])
        self.assertEqual(['physics.droplets'], unknown['pending_applicability'][0]['unknown_conditions'])
        disabled = harness.compose_configuration_rules([definition], {'physics': {'droplets': False}})
        self.assertEqual([], disabled['active_rules'])
        self.assertEqual([], disabled['pending_applicability'])

    def test_conflicts_are_order_independent_and_never_override(self):
        first = pack(rule('TEST-FIRST', check={'operation': 'equals', 'field': 'model', 'expected': 'a'}), name='first')
        second = pack(rule('TEST-SECOND', layer='scenario', check={'operation': 'one_of', 'field': 'model', 'expected': ['b']}), name='second')
        result = harness.compose_configuration_rules([first, second], {'model': 'a'})
        self.assertEqual(result, harness.compose_configuration_rules([second, first], {'model': 'a'}))
        self.assertEqual('conflict', result['status'])
        self.assertEqual(['TEST-FIRST', 'TEST-SECOND'], result['conflicts'][0]['rule_ids'])

    def test_unit_conflict_and_bool_number_are_not_coerced(self):
        first = rule('TEST-KG')
        second = rule('TEST-G', check={'operation': 'required', 'field': 'parameters.flow', 'unit': 'g/s'})
        result = harness.compose_configuration_rules([pack(first, second)], {})
        self.assertEqual('incompatible_units', result['conflicts'][0]['reason'])
        result = harness.compose_configuration_rules([pack(rule(check={
            'operation': 'equals', 'field': 'enabled', 'expected': True,
        }))], {'enabled': 1})
        self.assertEqual('incompatible_value', result['findings'][0]['code'])

    def test_duplicate_ids_and_executable_expressions_are_rejected(self):
        with self.assertRaises(ValidationError):
            ConfigurationHarness.model_validate(pack(rule(), rule()))
        with self.assertRaises(harness.HarnessError):
            harness.compose_configuration_rules([pack(rule(), name='one'), pack(rule(), name='two')], {})
        with self.assertRaises(ValidationError):
            ConfigurationRule.model_validate(rule(applies_when={'__import__("os")': True}))
        with self.assertRaises(ValidationError):
            ConfigurationRule.model_validate(rule(check={'operation': 'exec', 'field': 'flow'}))

    def test_wrong_distribution_rejected_even_for_same_version(self):
        rows, _ = harness.configuration_harness_inventory()
        context = {'profile': {'id': 'fm-firefoam-v2306',
                               'identity': {'distribution': 'openfoam-com', 'version': 'v2306'}}}
        result = harness.compose_configuration_rules(rows, context)
        finding = next(row for row in result['findings'] if row['rule_id'] == 'FM-RELEASE-BINDING')
        self.assertEqual('incompatible_value', finding['code'])

    def test_thermal_link_does_not_require_a_scheduled_activation_time(self):
        rows, _ = harness.configuration_harness_inventory()
        context = {'physics': {'droplets': True}, 'intent': {'spray_activation': 'thermal_link'}}
        result = harness.compose_configuration_rules(rows, context)
        self.assertFalse(any('activation_time' in row['check']['field'] for row in result['active_rules']))
        self.assertFalse(any(row['rule_id'] == 'DROPLETS-ACTIVATION-MODE' for row in result['findings']))

    def test_changed_pack_has_different_evidence_pin(self):
        value = pack(rule())
        first = harness.compose_configuration_rules([value], {})['harnesses']
        value['version'] = '0.2.0'
        second = harness.compose_configuration_rules([value], {})['harnesses']
        self.assertNotEqual(first[0]['definition_hash'], second[0]['definition_hash'])

    def test_invalid_and_symlinked_rule_packs_are_diagnostics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'rules').mkdir()
            path = root / 'rules/configuration_rules.json'
            path.write_text('{"invalid": true}')
            with patch.object(harness, 'HARNESS_ROOT', root):
                self.assertEqual([], harness.configuration_harness_inventory()[0])
                self.assertEqual(1, len(harness.configuration_harness_inventory()[1]))
                path.unlink()
                path.symlink_to(ROOT / 'harness/common/configuration_rules.json')
                self.assertEqual(1, len(harness.configuration_harness_inventory()[1]))


if __name__ == '__main__':
    unittest.main()
