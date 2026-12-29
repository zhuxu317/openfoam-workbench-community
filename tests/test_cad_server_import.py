import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from api import freecad
from core import case_paths


def fake_response(case: Path, source_name: str) -> freecad.FreeCadImportResponse:
    """Stand in for the worker + revision stages; only the copy and allocation are real."""
    geometry = {
        'case_path': str(case),
        'params': {'source': 'freecad', 'modules': [], 'stl_url': f'{case}/surface.stl'},
    }
    return freecad.FreeCadImportResponse(
        case_name=case.name,
        case_path=str(case),
        provider_status='experimental',
        workflow_patch={'geometry': geometry},
    )


class CadServerImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.roots = self.root / 'data'
        self.roots.mkdir()
        self.outside = self.root / 'outside'
        self.outside.mkdir()
        self.cases = self.root / 'cases'
        original_roots = freecad.settings.prepfoam_cad_import_roots
        freecad.settings.prepfoam_cad_import_roots = str(self.roots)
        self.addCleanup(setattr, freecad.settings, 'prepfoam_cad_import_roots', original_roots)
        original_case_roots = {module: module.DEFAULT_CASES_ROOT for module in (freecad, case_paths)}

        def assert_roots_restored():
            for module, original in original_case_roots.items():
                self.assertEqual(module.DEFAULT_CASES_ROOT, original)

        self.addCleanup(assert_roots_restored)
        for module in (freecad, case_paths):
            root_patch = patch.object(module, 'DEFAULT_CASES_ROOT', self.cases)
            root_patch.start()
            self.addCleanup(root_patch.stop)
        allocation = freecad._allocate_case

        def allocate_inside_temp(name):
            allocated = allocation(name)
            self.assertEqual(allocated.parent.resolve(), self.cases.resolve())
            return allocated

        allocation_patch = patch.object(freecad, '_allocate_case', side_effect=allocate_inside_temp)
        allocation_patch.start()
        self.addCleanup(allocation_patch.stop)
        self.build_patch = patch.object(freecad, '_build_case_from_source', fake_response)
        self.build_patch.start()
        self.addCleanup(self.build_patch.stop)

    def part(self, name='part.step', body=b'ISO-10303-21;', directory=None):
        target = (directory or self.roots) / name
        target.write_bytes(body)
        return target

    def inspect(self, path):
        return freecad._inspect_server_source(str(path))[0]

    def import_request(self, path, case_name='imported', receipt=None):
        inspection = self.inspect(path)
        response = freecad.import_freecad_case_from_server(freecad.CadServerImportRequest(
            path=str(path), receipt=receipt if receipt is not None else inspection.receipt, case_name=case_name))
        self.assertEqual(Path(response.case_path).parent.resolve(), self.cases.resolve())
        return response

    def test_both_case_roots_are_isolated(self):
        self.assertEqual(freecad.DEFAULT_CASES_ROOT, self.cases)
        self.assertEqual(case_paths.DEFAULT_CASES_ROOT, self.cases)

    # ---------- containment ----------

    def test_rejects_traversal_outside_the_allowed_roots(self):
        secret = self.outside / 'secret.step'
        secret.write_bytes(b'secret')
        for attempt in (
            str(self.roots / '..' / 'outside' / 'secret.step'),
            f'{self.roots}/../outside/secret.step',
            str(self.roots / 'nested' / '..' / '..' / 'outside' / 'secret.step'),
        ):
            with self.assertRaises(HTTPException) as caught:
                self.inspect(attempt)
            self.assertEqual(caught.exception.status_code, 403)
        self.assertEqual(secret.read_bytes(), b'secret')

    def test_rejects_a_relative_or_empty_path(self):
        for attempt in ('data/part.step', '   '):
            with self.assertRaises(HTTPException) as caught:
                self.inspect(attempt)
            self.assertEqual(caught.exception.status_code, 400)

    def test_rejects_a_symlink_whose_final_component_escapes(self):
        """The link resolves to its target before containment, so it is refused as a
        path outside the roots rather than read."""
        link = self.roots / 'escape.step'
        link.symlink_to(self.outside / 'secret.step')
        with self.assertRaises(HTTPException) as caught:
            self.inspect(link)
        self.assertEqual(caught.exception.status_code, 403)

    def test_rejects_a_parent_directory_swapped_to_a_symlink(self):
        """O_NOFOLLOW only covers the final component, so containment is rechecked on the
        descriptor the kernel actually opened."""
        outside_dir = self.outside / 'swap'
        outside_dir.mkdir()
        (outside_dir / 'part.step').write_bytes(b'outside-payload')
        inside = self.roots / 'nested'
        inside.mkdir()
        inside.rmdir()
        inside.symlink_to(outside_dir)
        with self.assertRaises(HTTPException) as caught:
            self.inspect(inside / 'part.step')
        self.assertEqual(caught.exception.status_code, 403)

    def test_rejects_a_directory_and_a_special_file(self):
        (self.roots / 'sub').mkdir()
        with self.assertRaises(HTTPException) as caught:
            self.inspect(self.roots / 'sub')
        self.assertEqual(caught.exception.status_code, 400)
        fifo = self.roots / 'pipe.step'
        os.mkfifo(fifo)
        with self.assertRaises(HTTPException) as caught:
            self.inspect(fifo)
        self.assertEqual(caught.exception.status_code, 400)

    # ---------- file eligibility ----------

    def test_rejects_unsupported_empty_and_oversize_files(self):
        notes = self.part('notes.txt', b'hello')
        with self.assertRaises(HTTPException) as unsupported:
            self.inspect(notes)
        self.assertEqual(unsupported.exception.status_code, 422)

        empty = self.part('empty.step', b'')
        with self.assertRaises(HTTPException) as blank:
            self.inspect(empty)
        self.assertEqual(blank.exception.status_code, 400)

        oversize = self.roots / 'big.step'
        with oversize.open('wb') as handle:
            handle.truncate(freecad.MAX_UPLOAD_BYTES + 1)
        with self.assertRaises(HTTPException) as too_big:
            self.inspect(oversize)
        self.assertEqual(too_big.exception.status_code, 413)

    def test_read_is_bounded_even_when_the_source_grows_after_the_stat(self):
        """The pre-read stat is an early exit, not the limit: the read is bounded too."""
        growing = self.part('grow.step', b'a' * 4096)
        real_fstat = os.fstat

        def understated(descriptor):
            details = list(real_fstat(descriptor))
            details[6] = 512  # st_size, as if the file had not grown yet
            return os.stat_result(details)

        with patch.object(freecad, 'MAX_UPLOAD_BYTES', 1024), \
                patch('os.fstat', understated):
            with self.assertRaises(HTTPException) as caught:
                freecad._inspect_server_source(str(growing))
        self.assertEqual(caught.exception.status_code, 413)
        self.assertTrue(growing.exists())

    # ---------- listing ----------

    def test_lists_roots_when_no_path_is_given(self):
        listing = freecad.list_server_cad_sources('')
        self.assertEqual(listing.roots, [str(self.roots.resolve())])
        self.assertEqual([entry.name for entry in listing.directories], [self.roots.name])
        self.assertEqual(listing.files, [])
        self.assertFalse(listing.truncated)

    def test_lists_only_directories_and_supported_cad_files(self):
        (self.roots / 'sub').mkdir()
        self.part('a.step')
        self.part('b.FCStd')
        self.part('skip.txt', b'x')
        listing = freecad.list_server_cad_sources(str(self.roots))
        self.assertEqual([entry.name for entry in listing.directories], ['sub'])
        self.assertEqual(sorted(entry.name for entry in listing.files), ['a.step', 'b.FCStd'])
        self.assertIsNone(listing.parent)
        self.assertFalse(listing.truncated)

    def test_caps_the_listing_and_reports_truncation(self):
        for index in range(freecad.CAD_IMPORT_LISTING_CAP + 25):
            self.part(f'part{index:04d}.step')
        listing = freecad.list_server_cad_sources(str(self.roots))
        self.assertEqual(len(listing.files), freecad.CAD_IMPORT_LISTING_CAP)
        self.assertTrue(listing.truncated)

    def test_up_stops_at_the_root_and_never_offers_an_ancestor_above_it(self):
        nested = self.roots / 'a' / 'b'
        nested.mkdir(parents=True)
        self.assertEqual(
            freecad.list_server_cad_sources(str(self.roots / 'a')).parent,
            str(self.roots.resolve()),
        )
        self.assertIsNone(freecad.list_server_cad_sources(str(self.roots)).parent)

    def test_browse_outside_roots_is_refused(self):
        with self.assertRaises(HTTPException) as caught:
            freecad.list_server_cad_sources(str(self.outside))
        self.assertEqual(caught.exception.status_code, 403)

    def test_browse_refuses_a_parent_directory_swapped_to_a_symlink(self):
        outside_dir = self.outside / 'swap'
        outside_dir.mkdir()
        (outside_dir / 'leak.step').write_bytes(b'outside')
        inside = self.roots / 'nested'
        inside.symlink_to(outside_dir)
        with self.assertRaises(HTTPException) as caught:
            freecad.list_server_cad_sources(str(inside))
        self.assertEqual(caught.exception.status_code, 403)

    def test_browse_reports_a_missing_or_non_directory_target(self):
        with self.assertRaises(HTTPException) as missing:
            freecad.list_server_cad_sources(str(self.roots / 'absent'))
        self.assertEqual(missing.exception.status_code, 404)
        self.part('solid.step')
        with self.assertRaises(HTTPException) as not_dir:
            freecad.list_server_cad_sources(str(self.roots / 'solid.step'))
        self.assertEqual(not_dir.exception.status_code, 400)

    def test_truncated_is_only_true_when_an_extra_entry_exists(self):
        for index in range(freecad.CAD_IMPORT_LISTING_CAP):
            self.part(f'part{index:04d}.step')
        exact = freecad.list_server_cad_sources(str(self.roots))
        self.assertEqual(len(exact.files), freecad.CAD_IMPORT_LISTING_CAP)
        self.assertFalse(exact.truncated)
        self.part('one_more.step')
        self.assertTrue(freecad.list_server_cad_sources(str(self.roots)).truncated)

    def test_an_unsupported_file_past_the_cap_does_not_report_truncation(self):
        for index in range(freecad.CAD_IMPORT_LISTING_CAP):
            self.part(f'part{index:04d}.step')
        for index in range(5):
            self.part(f'notes{index}.txt', b'x')
        listing = freecad.list_server_cad_sources(str(self.roots))
        self.assertEqual(len(listing.files), freecad.CAD_IMPORT_LISTING_CAP)
        self.assertFalse(listing.truncated)

    # ---------- import lifecycle ----------

    def test_import_copies_into_an_independent_case_and_leaves_the_source_alone(self):
        source = self.part('bracket.step', b'ISO-10303-21;END-ISO;')
        before = source.read_bytes()
        response = self.import_request(source, 'bracket_case')
        case = Path(response.case_path)
        self.addCleanup(lambda: __import__('shutil').rmtree(case, ignore_errors=True))
        self.assertEqual(case.name, 'bracket_case')
        self.assertEqual((case / '.prepfoam' / 'freecad' / 'source' / 'bracket.step').read_bytes(), before)
        self.assertEqual(source.read_bytes(), before)

    def test_a_changed_source_is_refused_after_inspection(self):
        source = self.part('drift.step', b'first')
        inspection = self.inspect(source)
        source.write_bytes(b'second-and-longer')
        with self.assertRaises(HTTPException) as caught:
            freecad.import_freecad_case_from_server(freecad.CadServerImportRequest(
                path=str(source), receipt=inspection.receipt, case_name='drift'))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(list(self.cases.iterdir()) if self.cases.exists() else [], [])

    def test_a_stale_receipt_cannot_import_another_file(self):
        first = self.part('first.step', b'first')
        second = self.part('second.step', b'second')
        inspection = self.inspect(first)
        with self.assertRaises(HTTPException) as caught:
            freecad.import_freecad_case_from_server(freecad.CadServerImportRequest(
                path=str(second), receipt=inspection.receipt, case_name='swap'))
        self.assertEqual(caught.exception.status_code, 409)

    def test_a_copy_detected_change_is_refused_and_removes_only_its_own_case(self):
        """The copied bytes are re-hashed, so a source that changes mid-copy cannot be imported."""
        source = self.part('moving.step', b'stable')
        inspection = self.inspect(source)
        real_chunks = freecad._source_chunks
        seen = []

        def flaky(descriptor):
            seen.append(descriptor)
            yield from real_chunks(descriptor) if len(seen) == 1 else iter([b'different'])

        with patch.object(freecad, '_source_chunks', flaky):
            with self.assertRaises(HTTPException) as caught:
                freecad.import_freecad_case_from_server(freecad.CadServerImportRequest(
                    path=str(source), receipt=inspection.receipt, case_name='moving'))
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(list(self.cases.iterdir()) if self.cases.exists() else [], [])

    def test_a_failed_lifecycle_removes_only_the_case_this_call_allocated(self):
        source = self.part('fail.step', b'x')
        neighbour = self.cases / 'existing_case'
        neighbour.mkdir(parents=True)
        (neighbour / 'keep.txt').write_text('untouched')
        with patch.object(freecad, '_build_case_from_source', _boom):
            with self.assertRaises(RuntimeError):
                self.import_request(source, 'failing')
        self.assertFalse((self.cases / 'failing').exists())
        self.assertTrue((neighbour / 'keep.txt').exists())

    def test_concurrent_allocation_never_shares_a_case(self):
        source = self.part('shared.step', b'x')
        first = self.import_request(source, 'shared')
        second = self.import_request(source, 'shared')
        self.addCleanup(lambda: __import__('shutil').rmtree(Path(first.case_path), ignore_errors=True))
        self.addCleanup(lambda: __import__('shutil').rmtree(Path(second.case_path), ignore_errors=True))
        self.assertNotEqual(first.case_path, second.case_path)
        self.assertEqual(Path(first.case_path).name, 'shared')
        self.assertEqual(Path(second.case_path).name, 'shared_1')

    def test_allocation_refuses_a_traversing_case_name(self):
        source = self.part('named.step', b'x')
        for name in ('..', '', '   ', '_tpl_thing'):
            with self.assertRaises(HTTPException) as caught:
                self.import_request(source, name)
            self.assertEqual(caught.exception.status_code, 422)

    def test_allocation_marks_the_directory_as_owned_before_cleanup(self):
        first = freecad._allocate_case('owned')
        self.addCleanup(lambda: __import__('shutil').rmtree(first, ignore_errors=True))
        self.assertTrue(first.is_dir())
        second = freecad._allocate_case('owned')
        self.addCleanup(lambda: __import__('shutil').rmtree(second, ignore_errors=True))
        self.assertNotEqual(first, second)

    def test_a_failure_while_setting_up_the_new_case_removes_only_that_case(self):
        """mkdir/write sit inside the owned-Case cleanup, so a permission or disk error
        cannot leave a partial Case behind."""
        source = self.part('setup.step', b'x')
        neighbour = self.cases / 'existing_case'
        neighbour.mkdir(parents=True)
        (neighbour / 'keep.txt').write_text('untouched')

        real_mkdir = Path.mkdir

        def failing_mkdir(self, *args, **kwargs):
            if '.prepfoam' in str(self):
                raise OSError(13, 'Permission denied')
            return real_mkdir(self, *args, **kwargs)

        with patch.object(Path, 'mkdir', failing_mkdir):
            with self.assertRaises(OSError):
                self.import_request(source, 'setup_boom')
        self.assertFalse((self.cases / 'setup_boom').exists())
        self.assertTrue((neighbour / 'keep.txt').exists())

    def test_a_write_failure_while_copying_removes_only_that_case(self):
        source = self.part('write.step', b'x')
        neighbour = self.cases / 'existing_case'
        neighbour.mkdir(parents=True)
        (neighbour / 'keep.txt').write_text('untouched')
        real_open = Path.open

        def failing_open(self, *args, **kwargs):
            if str(self).endswith('write.step'):
                raise OSError(28, 'No space left on device')
            return real_open(self, *args, **kwargs)

        with patch.object(Path, 'open', failing_open):
            with self.assertRaises(OSError):
                self.import_request(source, 'write_boom')
        self.assertFalse((self.cases / 'write_boom').exists())
        self.assertTrue((neighbour / 'keep.txt').exists())


def _boom(case, source):
    raise RuntimeError('worker failed')


if __name__ == '__main__':
    unittest.main()
