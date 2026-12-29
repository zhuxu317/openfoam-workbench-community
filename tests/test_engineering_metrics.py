import sys
import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
from fastapi import HTTPException
from core import channel_host, post_processing as post


class ObservationalMetrics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.case = Path(temp.name).resolve()
        self.a, self.b = self.samples("inlet", 0.1), self.samples("outlet", 0)
        self.sources = [{"id": "sample", "relative": "", "status": "finished", "current": True,
                         "mesh_bases": {}, "axis": "Iteration", "time_axis": {"kind": "iteration"},
                         "tables": [{"id": f.stem, "path": f.name} for f in (self.a,self.b)], "logs": []}]
        self.data = dict(quantities=[
            dict(id=key, name=key, unit="Pa", table_id=key, series="p") for key in ("inlet", "outlet")
        ] + [dict(id="dp", name="Pressure drop", expression=dict(left="inlet", op="-", right="outlet"))],
            criteria=[dict(id="range", name="Pressure range", quantity_id="dp", window=20, threshold=0.5, unit="Pa")])

    def samples(self, name, offset, count=710):
        path = self.case / (name+".dat")
        path.write_text("# Time p\n" + "".join(f"{x} {1+offset}\n" for x in range(count)))
        return path

    def evaluate(self):
        return post.evaluate_definitions(self.case, self.data, self.sources)

    def status(self):
        return self.evaluate()["criteria"]["range"]

    def test_complete_samples_not_display_decimation(self):
        self.assertEqual(710, self.evaluate()["quantities"]["dp"]["samples"])
        self.assertEqual("met", self.status()["status"])
        self.a.write_text(self.a.read_text().replace("700 1.1", "700 8.0"))
        self.assertEqual("notMet", self.status()["status"])
        self.data["criteria"][0].update(metric="relative_range", unit="%")
        self.assertGreater(self.status()["value"], 90)

    def test_read_access_does_not_invalidate_samples_but_a_replaced_table_does(self):
        stat = dict(st_dev=1, st_ino=2, st_size=100, st_mtime_ns=9, st_ctime_ns=10)
        stamp = post.metrics.observation_stamp
        self.assertEqual(stamp(SimpleNamespace(**stat, st_atime=0)), stamp(SimpleNamespace(**stat, st_atime=5)))
        read = post.read_observed_table
        def replace_after_read(*args, **kwargs):
            result = read(*args, **kwargs)
            if args[2] == 'inlet':
                replacement = self.case/'replacement'
                replacement.write_bytes(self.a.read_bytes())
                replacement.replace(self.a)
            return result
        with patch.object(post, 'read_observed_table', replace_after_read):
            self.assertEqual({'reason':'sourceChanged', 'status':'insufficient'}, self.status())

    def test_never_claim_success_for_missing_stale_misaligned_or_partial_runs(self):
        self.sources[0]["current"]=False
        self.assertEqual("historical", self.status()["reason"])
        self.sources[0]["current"]=None
        self.assertEqual("unverified", self.status()["reason"])
        self.sources[0]["current"]=True
        original = self.a.read_text()
        for text in (original.replace("Time","x"), original+"0 1.1\n", original[:-1],
                     original.replace("3 1.1\n",""), original+"# Time p\n", original+"NaN NaN\n",
                     original+" " * 2000001):
            self.a.write_text(text)
            self.assertEqual("insufficient", self.status()["status"])
        self.samples("inlet", .1, 19)
        self.samples("outlet", 0, 19)
        self.assertEqual("shortWindow", self.status()["reason"])
        self.a.unlink()
        self.assertEqual("insufficient", self.status()["status"])

    def test_reference_dimension_and_dag_validation(self):
        expr=self.data["quantities"][-1]["expression"]
        for invalid in (dict(op="**"), dict(left="dp"), dict(left="removed"), dict(left="__import__('os')")):
            with self.assertRaises(ValueError):
                post.Plan.model_validate({**self.data, "quantities":[*self.data["quantities"][:-1],
                    dict(id="dp",name="invalid",expression={**expr,**invalid})]})
        self.data["quantities"][1]["unit"]="m²/s²"
        with self.assertRaisesRegex(ValueError, "same SI"):
            self.evaluate()
        self.data["quantities"][1]["unit"]="Pa"
        self.data["quantities"].append(dict(self.data["quantities"][0]))
        with self.assertRaisesRegex(ValueError, "unique"):
            self.evaluate()

    def test_source_identity_and_division(self):
        self.data["quantities"][-1]["expression"]["op"]="/"
        self.data["criteria"][0]["unit"]="1"
        self.assertEqual("met",self.status()["status"])
        self.b.write_text(self.b.read_text().replace("100 1","100 0"))
        self.assertEqual("zeroDivision",self.status()["reason"])
        self.sources.append({**self.sources[0], "id":"older", "tables":[self.sources[0]["tables"].pop()]})
        self.assertEqual("sourceChanged",self.status()["reason"])

    def test_residual_window_is_independent_of_solver_tolerance(self):
        source="log.simpleFoam"
        self.sources[0]["logs"]=[source]
        text="".join(f"Time = {step}\nSolving for p, Initial residual = 0.1, Final residual = 1e-5, No Iterations 2\nExecutionTime = 1 s ClockTime = 2 s\n" for step in range(21))
        (self.case/source).write_text(text)
        self.data["quantities"]=[dict(id="dp",name="Initial residual",unit="1",
                                     residual=dict(source_id="sample", log=source, field="p"))]
        self.data["criteria"][0]["unit"]="1"
        self.assertEqual("met", self.status()["status"])
        (self.case/source).write_text(text.rsplit("ExecutionTime",1)[0])
        self.assertEqual("incomplete", self.status()["reason"])
        (self.case/source).write_text(text)
        self.data["quantities"][0]["residual"]["field"]="U"
        self.assertEqual("insufficient", self.status()["status"])

    def test_incomplete_columns_and_relative_threshold(self):
        rule=self.data["criteria"][0]
        rule.update(unit="%",metric="relative_range")
        self.assertEqual("met",self.status()["status"])
        self.a.write_text(self.a.read_text().replace("# Time p","# Time p U"))
        self.assertEqual("incomplete",self.status()["reason"])
        self.a.write_text(self.b.read_text())
        self.assertEqual("invalid",self.status()["reason"])

    def test_proposal_preview_merge_save_reopen_and_conflict(self):
        before=post.read_plan(self.case)
        args=dict(mode="stage-metric-review", review_revision="", document_revision=before["revision"],
                  metric=dict(draft_id="2679bf25-b08e-49b3-8a15-2d66149acbb1",item=self.data["quantities"][-1]))
        command=post.Command.model_validate(args)
        post.stage_metric_review(self.case, command, before["input_revision"], True)
        self.assertIsNone(post.read_metric_review(self.case, before))
        post.stage_metric_review(self.case, command, before["input_revision"], False)
        review=post.read_metric_review(self.case, before)
        self.assertEqual("pending", review["status"])
        self.assertEqual(before, post.read_plan(self.case))
        command.metric.item.name="Other"
        with self.assertRaises(HTTPException):
            post.stage_metric_review(self.case, command, before["input_revision"], False)
        with patch.object(post, "source_roots", return_value=[]):
            values=(self.case,self.data,before["revision"],before["input_revision"])
            self.assertEqual("validated",post.save_plan(*values,preview=True)["status"])
            self.assertEqual(before,post.read_plan(self.case))
            saved=post.save_plan(*values)
            self.assertEqual("Pa",saved["document"]["quantities"][-1]["unit"])
            self.assertEqual(saved["document"],post.read_plan(self.case)["document"])
            self.assertEqual("stale",post.read_metric_review(self.case,saved)["status"])
            with self.assertRaises(HTTPException):
                post.save_plan(*values)

    def test_missing_host_is_not_an_approval(self):
        with patch.object(channel_host.platform,"system",return_value="Linux"), patch.object(
            channel_host.platform,"machine",return_value="x86_64"), patch.object(
            channel_host.sandbox,"landlock_version",side_effect=OSError("unavailable")):
            self.assertEqual("channel_landlock_required", channel_host.diagnostics())
