from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from openfoam_dict import dictionary_evidence
from core import tutorial_evidence as evidence


HEADER = 'FoamFile { version 2.0; format ascii; class dictionary; object fixture; }\n'


class DictionaryEvidenceTests(unittest.TestCase):
    def test_literals_keep_line_and_scope_and_ignore_comments(self):
        text = HEADER + '''// type evil;
application pimpleFoam;
boundaryField { "inlet.*" { type fixedValue; value uniform (1 0 0); } }
divSchemes { div(phi,U) Gauss linear; }
'''
        result = dictionary_evidence(text)
        self.assertEqual([], result['unresolved'])
        entries = {tuple(row['path']): row for row in result['entries']}
        self.assertEqual(3, entries[('application',)]['line'])
        self.assertEqual('fixedValue', entries[('boundaryField', 'inlet.*', 'type')]['value'])
        self.assertEqual('Gauss linear', entries[('divSchemes', 'div(phi,U)')]['value'])
        self.assertEqual('not_checked', result['native_validation'])

    def test_include_macro_code_and_duplicate_never_resolve(self):
        result = dictionary_evidence(HEADER + '''#include "common"
application $solver;
x 1; x 2;
code #{ system("touch forbidden"); #};
''')
        self.assertEqual('partial', result['status'])
        codes = {row['code'] for row in result['unresolved']}
        self.assertTrue({'function_entry', 'macro', 'duplicate_entry', 'dynamic_code'} <= codes)
        self.assertFalse(next(row for row in result['entries'] if row['path'] == ['application'])['literal'])

    def test_invalid_unclosed_or_deep_input_is_not_parsed_success(self):
        for text in ('a { b 1;', 'a "unterminated', 'a (1 2;', '/* missing', 'a {' * 70):
            with self.subTest(text=text[:20]):
                self.assertEqual('partial', dictionary_evidence(text)['status'])

    def test_quoted_comment_and_braces_are_literal(self):
        parsed = dictionary_evidence(HEADER + 'file "a//b{c}";')
        self.assertEqual([], parsed['unresolved'])
        self.assertEqual('"a//b{c}"', parsed['entries'][-1]['value'])


class TutorialEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'tutorials'
        self.root.mkdir()
        self.source = evidence.TutorialRoot('synthetic-v1', self.root, 'synthetic', 'v1')
        self.case = self.root / 'caseA'
        self.write('system/controlDict', HEADER + 'application pimpleFoam;\nlibs ("libExample.so");\n')
        self.write('constant/transportProperties', HEADER + 'transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] 1e-5;\n')
        self.write('0/U', HEADER.replace('class dictionary', 'class volVectorField')
                   + 'boundaryField { inlet { type fixedValue; value uniform (1 0 0); } }\n')
        self.write('Allrun', '#!/bin/sh\nrunApplication blockMesh\nrunApplication $(getApplication)\n')

    def write(self, relative, content):
        path = self.case / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def build(self, previous=None):
        return evidence.build_index([self.source], previous)

    def publish(self):
        directory = Path(self.temp.name) / 'cache'
        evidence.publish_reference_cache(self.build(), directory)
        for mock in (patch.object(evidence.settings, 'prepfoam_tutorial_evidence_dir', str(directory)),
                     patch.object(evidence, 'configured_roots', return_value=[self.source])):
            mock.start(); self.addCleanup(mock.stop)
        return directory

    def references(self):
        return evidence.installed_references(distribution='synthetic', version='v1', application='pimpleFoam')

    def test_published_reference_read_is_bounded_current_and_does_not_execute(self):
        directory = self.publish()
        with patch.object(evidence, 'build_index', side_effect=AssertionError('no request-time indexing')), \
                patch('subprocess.run', side_effect=AssertionError('no native execution')):
            report = self.references()
        self.assertEqual('candidates_found', report['status'], report)
        reference = report['references'][0]
        self.assertEqual('current', reference['source_review']['status'])
        self.assertNotIn(str(self.root), json.dumps(report))
        self.assertLessEqual(len(reference['snippets']), 24)
        self.assertEqual('not_run', reference['runtime_verification']['status'])
        self.assertLess((directory / 'catalog.json').stat().st_size, 3000)
        self.assertEqual('current', evidence.review_reference_pins([reference])[0]['status'])

    def test_source_content_and_new_inputs_make_pinned_evidence_stale_without_refresh(self):
        self.publish()
        pin = self.references()['references'][0]
        path = self.case / '0/U'
        original = path.read_text()
        path.write_text(original.replace('(1 0 0)', '(2 0 0)'))
        self.assertEqual('source_content_changed', evidence.review_reference_pins([pin])[0]['reason'])
        path.write_text(original)
        self.write('constant/newModel', HEADER + 'model extra;')
        self.assertEqual('source_file_set_changed', self.references()['references'][0]['source_review']['reason'])

    def test_pinned_tutorial_is_not_lost_when_ranking_changes(self):
        directory = self.publish()
        pin = self.references()['references'][0]
        for i in range(7):
            path = self.root / f'aaa{i}/system/controlDict'
            path.parent.mkdir(parents=True); path.write_text(HEADER + 'application pimpleFoam;')
        evidence.publish_reference_cache(self.build(), directory)
        self.assertEqual('current', evidence.review_reference_pins([pin])[0]['status'])

    def test_pin_batch_reads_catalog_and_roots_once_but_reviews_each_source(self):
        second = self.root / 'caseB/system/controlDict'
        second.parent.mkdir(parents=True)
        second.write_text(HEADER + 'application pimpleFoam;')
        self.publish()
        pins = self.references()['references']
        self.assertEqual(2, len(pins))
        with patch.object(evidence, '_cache_json', wraps=evidence._cache_json) as reads, \
                patch.object(evidence, 'configured_roots', return_value=[self.source]) as roots, \
                patch.object(evidence, '_source_review', wraps=evidence._source_review) as reviews:
            result = evidence.review_reference_pins(pins)
        self.assertTrue(all(row['status'] == 'current' for row in result))
        self.assertEqual(1, sum(call.args[1] == 'catalog.json' for call in reads.call_args_list))
        roots.assert_called_once()
        self.assertEqual(2, reviews.call_count)

    def test_next_review_rehashes_source_even_when_size_and_mtime_are_unchanged(self):
        import os
        self.publish()
        pins = self.references()['references']
        self.assertEqual('current', evidence.review_reference_pins(pins)[0]['status'])
        path = self.case / 'constant/transportProperties'
        before = path.stat()
        path.write_text(path.read_text().replace('1e-5', '2e-5'))
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertEqual(before.st_size, path.stat().st_size)
        self.assertEqual(before.st_mtime_ns, path.stat().st_mtime_ns)
        self.assertEqual('source_content_changed', evidence.review_reference_pins(pins)[0]['reason'])

    def test_empty_pin_review_does_not_open_cache(self):
        with patch.object(evidence, '_cache_json', side_effect=AssertionError('unexpected cache access')):
            self.assertEqual([], evidence.review_reference_pins([]))

    def test_cache_missing_corrupted_or_unconfigured_never_claims_evidence(self):
        directory = self.publish()
        catalog_path = directory / 'catalog.json'
        original = catalog_path.read_text()
        with patch.object(evidence, 'configured_roots', return_value=[]):
            report = self.references()
        self.assertEqual('review_required', report['status'])
        self.assertEqual([], report['references'])
        catalog = json.loads(original)
        catalog['tutorials'][0]['shard'] = '../secret'
        catalog_path.write_text(json.dumps(catalog))
        self.assertEqual('index_unavailable', self.references()['status'])
        catalog_path.write_text(original)
        actual = json.loads(original)['tutorials'][0]['shard']
        (directory / (actual + '.json')).write_text('{}')
        self.assertEqual('index_unavailable', self.references()['status'])
        with patch.object(evidence.settings, 'prepfoam_tutorial_evidence_dir', ''):
            self.assertEqual('not_indexed', self.references()['status'])

    def test_source_symlink_and_changed_include_require_review(self):
        self.write('system/common', 'reference 1;')
        self.write('system/controlDict', HEADER + 'application pimpleFoam;\n#include "common"\n')
        self.publish()
        path = self.case / 'system/common'
        outside = Path(self.temp.name) / 'private'; outside.write_text('PRIVATE')
        path.unlink(); path.symlink_to(outside)
        report = self.references()
        self.assertEqual('review_required', report['status'])
        self.assertNotIn('PRIVATE', json.dumps(report))

    def test_publication_is_deterministic_and_rejects_source_directory(self):
        directory = self.publish()
        before = {p.name: p.read_bytes() for p in directory.glob('*.json')}
        evidence.publish_reference_cache(self.build(), directory)
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.glob('*.json')})
        with self.assertRaises(ValueError):
            evidence.publish_reference_cache(self.build(), self.root / 'output')

    def test_index_is_readonly_and_has_traceable_example_evidence(self):
        original = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in self.root.rglob('*') if path.is_file()}
        with patch('subprocess.run', side_effect=AssertionError('must not execute')):
            result = self.build()
        self.assertEqual(1, len(result['tutorials']))
        row = result['tutorials'][0]
        self.assertEqual('pimpleFoam', row['application'])
        self.assertEqual('tutorial_example', row['application_evidence'][0]['origin'])
        self.assertEqual('system/controlDict', row['application_evidence'][0]['file'])
        self.assertEqual('not_run', row['runtime_verification']['status'])
        self.assertEqual('inlet', row['boundary_conditions'][0]['patch'])
        self.assertEqual('U', row['fields'][0]['name'])
        self.assertEqual('partial', row['static_status'])
        self.assertEqual('runApplication', row['preprocessing'][0]['tokens'][0])
        self.assertNotIn('defaults', row)
        self.assertEqual(original, {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                                   for path in self.root.rglob('*') if path.is_file()})

    def test_repeated_build_is_deterministic_and_reuses_unchanged_content(self):
        first = self.build()
        self.assertEqual(first, self.build())
        with patch.object(evidence, '_observe', side_effect=AssertionError('unchanged inputs should not reparse')):
            second = self.build(first)
        self.assertEqual(first['tutorials'], second['tutorials'])
        self.assertEqual(1, second['refresh']['reused'])

    def test_content_change_same_size_invalidates_evidence(self):
        first = self.build()
        path = self.case / 'system/controlDict'
        old_stat = path.stat()
        path.write_text(path.read_text().replace('pimpleFoam', 'simpleFoam'))
        os.utime(path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns))
        second = self.build(first)
        row = first['tutorials'][0]
        self.assertEqual([row['tutorial_id']], second['refresh']['review_required_for_tutorials'])
        self.assertEqual('review_required', evidence.review_evidence([
            {'rule_id': 'R-1', 'tutorial_id': row['tutorial_id'], 'content_fingerprint': row['content_fingerprint']}
        ], second)[0]['status'])

    def test_removed_tutorial_invalidates_pinned_rule(self):
        first = self.build()
        second = evidence.build_index([], first)
        self.assertEqual([first['tutorials'][0]['tutorial_id']], second['refresh']['removed'])

    def test_unresolved_dependencies_do_not_follow_links_or_external_paths(self):
        secret = Path(self.temp.name) / 'private'
        secret.write_text('SECRET_NOT_FOR_INDEX')
        (self.case / 'constant/linked').symlink_to(secret)
        (self.case / 'system/link').symlink_to(secret)
        self.write('system/controlDict', HEADER + '''application pimpleFoam;
#include "link"
#include "../../../private"
#includeEtc "caseDicts/example"
// #include "not-real"
''')
        result = self.build()
        self.assertNotIn('SECRET_NOT_FOR_INDEX', json.dumps(result))
        deps = result['tutorials'][0]['dependencies']
        self.assertEqual(3, len(deps))
        self.assertEqual({'symlink_not_read', 'outside_root_not_read', 'runtime_resolution_required'},
                         {row['status'] for row in deps})
        self.assertFalse(result['tutorials'][0]['fingerprint_complete'])

    def test_symlinked_directory_and_cases_are_not_traversed(self):
        outside = Path(self.temp.name) / 'outside'
        (outside / 'system').mkdir(parents=True)
        (outside / 'system/controlDict').write_text(HEADER + 'application forbidden;')
        (self.root / 'linkedCase').symlink_to(outside, target_is_directory=True)
        (self.case / 'constant/linkedDir').symlink_to(outside, target_is_directory=True)
        result = self.build()
        self.assertEqual(1, len(result['tutorials']))
        self.assertNotIn('forbidden', json.dumps(result))

    def test_shared_include_fingerprint_invalidates_without_expansion(self):
        (self.root / 'common').write_text('reference 0.1;')
        self.write('system/controlDict', HEADER + 'application pimpleFoam;\n#include "../../common"\n')
        first = self.build()
        self.assertEqual('not_evaluated', first['tutorials'][0]['dependencies'][0]['expansion'])
        (self.root / 'common').write_text('reference 0.2;')
        second = self.build(first)
        self.assertEqual(1, len(second['refresh']['changed']))
        self.assertNotIn('reference', [row['path'][-1] for row in second['tutorials'][0]['entries']])

    def test_transitive_dependency_and_cycle_are_explicit(self):
        (self.root / 'common').write_text('#include "child"\n')
        (self.root / 'child').write_text('reference 0.1;')
        self.write('system/controlDict', HEADER + 'application pimpleFoam;\n#include "../../common"\n')
        first = self.build()
        (self.root / 'child').write_text('#include "common"\n')
        second = self.build(first)
        row = second['tutorials'][0]
        self.assertEqual(1, len(second['refresh']['changed']))
        self.assertIn('include_cycle', {item['status'] for item in row['dependencies']})
        review = evidence.review_evidence([{'tutorial_id': row['tutorial_id'],
                                           'content_fingerprint': row['content_fingerprint']}], second)[0]
        self.assertEqual('review_required', review['status'])
        self.assertEqual('incomplete_fingerprint', review['reason'])

    def test_limits_and_binary_fields_are_visible(self):
        self.write('constant/large', 'A' * 300)
        (self.case / '0/binary').write_bytes(b'FoamFile\0BINARY')
        with patch.object(evidence, 'MAX_FILE_BYTES', 250):
            row = self.build()['tutorials'][0]
        codes = {item['code'] for item in row['unresolved']}
        self.assertTrue({'size_limit', 'not_text_or_text_limit'} <= codes)
        self.assertFalse(row['fingerprint_complete'])

    def test_runtime_outputs_are_neither_scanned_nor_run_evidence(self):
        self.write('processor0/system/controlDict', HEADER + 'application forbidden;')
        self.write('1/T', 'not input')
        self.write('postProcessing/result', 'converged')
        self.write('log.fireFoam', 'End')
        self.write('constant/polyMesh/points', 'generated')
        result = self.build()
        row = result['tutorials'][0]
        self.assertEqual(1, len(result['tutorials']))
        self.assertEqual('not_run', row['runtime_verification']['status'])
        self.assertFalse(any('polyMesh' in item['path'] for item in row['input_files']))

    def test_script_only_collection_is_listed_as_unresolved(self):
        group = self.root / 'collection'
        group.mkdir()
        (group / 'Allrun').write_text('runApplication $(chooseSolver)\n')
        result = self.build()
        row = next(row for row in result['tutorials'] if row['name'] == 'collection')
        self.assertIsNone(row['application'])
        self.assertIn('application_unresolved', {item['code'] for item in row['unresolved']})

    def test_dictionary_fragment_is_indexed_without_claiming_include_expansion(self):
        self.write('constant/cloudProperties', HEADER + 'injectionModels {\n#include "injectorDict"\n}\n')
        self.write('constant/injectorDict', 'spray { type coneInjection; SOI 30; }\n')
        row = self.build()['tutorials'][0]
        observed = next(item for item in row['entries'] if item['path'] == ['spray', 'SOI'])
        self.assertEqual('30', observed['value'])
        self.assertEqual('tutorial_example', observed['origin'])
        self.assertEqual('dictionary_fragment', observed['document_kind'])
        self.assertFalse(any(item['path'] == ['injectionModels', 'spray', 'SOI'] for item in row['entries']))

    def test_configured_roots_use_release_metadata_not_banner_guess(self):
        stock = Path(self.temp.name) / 'stock'
        (stock / 'META-INFO').mkdir(parents=True)
        (stock / 'META-INFO/api-info').write_text('api=2206\npatch=0\n')
        with patch.object(evidence.settings, 'prepfoam_openfoam_root', str(stock)), \
             patch.object(evidence.settings, 'prepfoam_fm_firefoam_root', str(Path(self.temp.name) / 'missing')), \
             patch.object(evidence.settings, 'prepfoam_tutorial_roots', str(self.root)):
            roots = evidence.configured_roots()
        self.assertEqual('v2206', roots[0].version)
        self.assertEqual('unknown', roots[-1].distribution)
        self.assertIsNone(roots[-1].version)
        self.assertEqual(4, len(roots))

    def test_reference_matching_is_release_and_distribution_specific(self):
        index = self.build()
        row = index['tutorials'][0]
        self.assertEqual([], evidence.select_references(index, distribution='other', version='v1', application='pimpleFoam'))
        self.assertEqual([], evidence.select_references(index, distribution='synthetic', version='v2', application='pimpleFoam'))
        self.assertEqual([], evidence.select_references(index, distribution='unknown', version='v1', application='pimpleFoam'))
        match = evidence.select_references(index, distribution='synthetic', version='v1', application='pimpleFoam',
                                           boundary_types=('fixedValue',))[0]
        self.assertEqual(['fixedValue'], match['matched_boundary_types'])
        self.assertEqual(row['content_fingerprint'], match['content_fingerprint'])
        self.assertEqual('candidate_requires_adapter_validation', match['compatibility'])
        self.assertEqual('tutorial_examples_not_defaults', match['values_are'])
        self.assertLessEqual(len(match['snippets']), 24)

    def test_rule_source_binding_has_actual_file_and_line_not_automatic_acceptance(self):
        index = self.build()
        rule = {'rule_id': 'TEST-RULE', 'evidence': [{'kind': 'tutorial', 'reference': 'synthetic:v1/caseA',
                                                    'location': 'system/controlDict:application', 'status': 'observed'}]}
        bound = evidence.bind_rule_sources([rule], index)[0]
        self.assertEqual('observed', bound['status'])
        self.assertEqual(2, bound['entries'][0]['line'])
        self.assertIn('sha256', bound['file'])
        self.assertEqual('observed', bound['rule_evidence_status'])
        self.assertEqual('not_run', bound['runtime_verification'])
        rule['evidence'][0]['reference'] = 'synthetic:v2/caseA'
        self.assertEqual('source_missing', evidence.bind_rule_sources([rule], index)[0]['status'])


if __name__ == '__main__':
    unittest.main()
