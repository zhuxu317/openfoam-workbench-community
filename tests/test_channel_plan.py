"""Review the channel plan without exposing custom or existing OpenFOAM inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from fastapi import HTTPException
from tests import test_codex_bridge as fixtures
from core.case_configuration import CONFIG_FILE, META_FILE, read_config
from core.channel_teaching import configuration, from_plan, matches_plan
from core.plan_preparation import _compile_channel


def planned(**changes):
    values = dict(length_m=.3, width_m=.04, height_m=.01, flow_m3_s=8e-6, outlet_m2_s2=0)
    return SimpleNamespace(values={**values, **changes}, objects=[], sweep=None)


class ChannelPlan(unittest.TestCase):
    def test_uniform_profile_round_trip_preserves_axis_and_outlet(self):
        self.assertEqual(configuration('constant_uniform'), from_plan(planned().values))
        cfg = from_plan(planned(length_m=.4, width_m=.05, height_m=.02,
                                flow_m3_s=3e-5, outlet_m2_s2=-1).values)
        self.assertTrue(matches_plan(cfg))
        self.assertEqual(.05, cfg.inlet_function.height_m)
        self.assertEqual(.03, cfg.inlet_function.time_values_s_mps[0][1])
        bc = {b.target: b.parameters for b in cfg.boundaries}
        self.assertEqual([.03, 0, 0], bc['xmin']['velocity'].value)
        self.assertEqual(-1, bc['xmax']['pressure'].value)
        cfg.parameters['delta_t'].value = .002
        self.assertFalse(matches_plan(cfg))
        self.assertFalse(matches_plan(configuration('ramp_parabolic')))

    def test_no_partial_or_unphysical_values(self):
        for change in (dict(width_m=0), dict(temperature_k=300), dict(flow_m3_s=-1),
                       dict(height_m=float('nan')),dict(outlet_m2_s2=False)):
            with self.assertRaises(ValueError):
                from_plan(planned(**change).values)

    def test_preview_limits_writes_and_existing_files_are_preserved(self):
        with TemporaryDirectory() as tmp:
            case = Path(tmp).resolve()
            original = configuration('constant_uniform')
            (case/CONFIG_FILE).write_text(original.model_dump_json())
            self.assertEqual({}, _compile_channel(case, planned()))
            change = planned(flow_m3_s=1e-5)
            self.assertEqual({CONFIG_FILE, META_FILE}, set(_compile_channel(case, change)))
            self.assertEqual(original, read_config(case))
            (case/'0').mkdir()
            (case/'0/U').write_text('custom velocity')
            with self.assertRaises(HTTPException) as err:
                _compile_channel(case, change)
            self.assertEqual(422, err.exception.status_code)
            self.assertEqual('custom velocity', (case/'0/U').read_text())
