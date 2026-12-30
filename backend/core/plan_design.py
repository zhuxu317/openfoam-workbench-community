"""Simulation design intent. The same field and unit catalog drives the UI and Codex."""
from __future__ import annotations

from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

# (English, Chinese, unit, inclusive minimum, exclusive minimum, maximum)
FIELDS = {
    'length_m': ('Length', '长度', 'm', None, 0, None),
    'width_m': ('Width', '宽度', 'm', None, 0, None),
    'height_m': ('Height', '高度', 'm', None, 0, None),
    'flow_m3_s': ('Volume flow', '体积流量', 'm³/s', 0, None, None),
    'outlet_m2_s2': ('Outlet kinematic pressure', '出口运动学压力', 'm²/s²', None, None, None),
    'inlet_speed_m_s': ('Inlet speed', '入口速度', 'm/s', 0, None, None),
    'step_height_m': ('Step height', '台阶高度', 'm', None, 0, None),
    'inlet_k_m2_s2': ('Inlet turbulent kinetic energy', '入口湍动能 k', 'm²/s²', 0, None, None),
    'inlet_omega_s_inv': ('Inlet specific dissipation rate', '入口比耗散率 ω', 's⁻¹', None, 0, None),
    'viscosity_m2_s': ('Kinematic viscosity', '运动黏度', 'm²/s', None, 0, None),
    'hot_wall_k': ('Plate outer-wall temperature', '固体层外壁温度（hot）', 'K', None, 0, None),
    'cold_wall_k': ('Air outer-wall temperature', '空气层外壁温度（cold）', 'K', None, 0, None),
    'air_layer_m': ('Air layer thickness', '空气层厚度', 'm', None, 0, None),
    'plate_layer_m': ('Plate thickness', '固体层厚度', 'm', None, 0, None),
    'solid_conductivity_w_m_k': ('Solid thermal conductivity', '固体导热系数', 'W/(m·K)', None, 0, None),
    'inlet_temperature_k': ('Inlet temperature', '入口温度', 'K', None, 0, None),
    'heat_source_power_w': ('Boundary heating power', '边界加热功率', 'W', 0, None, None),
    'body_length_m': ('Car body length', '车身长度', 'm', None, 0, None),
    'cabin_height_m': ('Cabin height', '座舱高度', 'm', None, 0, None),
    'reference_area_m2': ('Aerodynamic reference area', '气动参考面积', 'm²', None, 0, None),
    'omega_rad_s': ('Angular velocity', '角速度', 'rad/s', None, None, None),
    'ambient_c': ('Ambient temperature', '环境温度', '°C', None, -273.15, None),
    'temperature_c': ('Surface temperature', '表面温度', '°C', None, -273.15, None),
    'power_w': ('Power', '发热功率', 'W', 0, None, None),
    'hrr_kw': ('Heat release rate', '热释放速率', 'kW', 0, None, None),
    'wind_m_s': ('Wind speed', '风速', 'm/s', 0, None, None),
    'angle_deg': ('Direction from +X toward +Y', '方向（+X 转向 +Y）', '°', 0, None, 360),
    'cell_m': ('Target cell size', '目标网格尺寸', 'm', None, 0, None),
    'x_m': ('X', 'X', 'm', None, None, None),
    'y_m': ('Y', 'Y', 'm', None, None, None),
    'z_m': ('Z', 'Z', 'm', None, None, None),
}
MODELS = {
    'general': ('General', '通用', [], []),
    'channel': ('Internal flow', '通道内流', ['length_m', 'width_m', 'height_m', 'flow_m3_s', 'outlet_m2_s2'], []),
    'mixer': ('Mixer', '混合器', ['omega_rad_s'], ['feed']),
    'backward_step': ('Backward-facing step', '后向台阶', ['step_height_m', 'inlet_speed_m_s', 'outlet_m2_s2',
                       'inlet_k_m2_s2', 'inlet_omega_s_inv', 'viscosity_m2_s'], []),
    'cht_two_layer': ('Two-layer conjugate heat transfer', '双层共轭传热', ['hot_wall_k', 'cold_wall_k',
                      'plate_layer_m', 'air_layer_m', 'solid_conductivity_w_m_k'], []),
    'cooling': ('Electronics cooling', '电子散热', ['ambient_c', 'inlet_temperature_k', 'inlet_speed_m_s',
                 'heat_source_power_w'], ['chip', 'fan']),
    'car_aero': ('Car external aerodynamics', '车外流', ['body_length_m', 'cabin_height_m', 'inlet_speed_m_s',
                  'outlet_m2_s2', 'viscosity_m2_s', 'reference_area_m2'], []),
    'urban': ('Urban heat', '城市热环境', ['ambient_c', 'wind_m_s', 'angle_deg'], ['building']),
    'fire': ('Fire & ventilation', '火灾与通风', ['ambient_c'], ['fire', 'vent']),
}
OBJECTS = {
    'chip': ('Chip', '芯片', ['power_w']),
    'fan': ('Fan', '风扇', ['flow_m3_s']),
    'building': ('Building', '建筑', ['height_m', 'temperature_c']),
    'feed': ('Feed', '进料口', ['flow_m3_s']),
    'fire': ('Fire source', '火源', ['hrr_kw']),
    'vent': ('Vent', '通风口', ['flow_m3_s']),
    'probe': ('Monitor', '监测点', []),
}
COORDS = ['x_m', 'y_m', 'z_m']
GoalMode = Literal['observe', 'minimize', 'maximize', 'lt', 'lte', 'gt', 'gte']
COMPARATORS = {'lt': '<', 'lte': '≤', 'gt': '>', 'gte': '≥'}
CATALOG = {
    'goal_modes': get_args(GoalMode),
    'fields': {k: dict(en=en, zh=zh, unit=u, min=lo, above=gt, max=hi)
               for k, (en, zh, u, lo, gt, hi) in FIELDS.items()},
    'models': {k: dict(en=en, zh=zh, fields=keys + ['cell_m'], kinds=kinds + ['probe'])
               for k, (en, zh, keys, kinds) in MODELS.items()},
    'objects': {k: dict(en=en, zh=zh, fields=keys + COORDS)
                for k, (en, zh, keys) in OBJECTS.items()},
}
Num = Annotated[float, Field(strict=True, allow_inf_nan=False, ge=-1e12, le=1e12)]
Id = Annotated[str, Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,47}$')]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class Component(Strict):
    id: Id
    kind: str = Field(max_length=32)
    name: str = Field(min_length=1, max_length=80)
    values: dict[str, Num] = Field(default_factory=dict, max_length=8)
    note: str = Field('', max_length=300)


class StudySource(Strict):
    study: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$')
    metric: str = Field(pattern=r'^[A-Za-z][A-Za-z0-9_-]{0,63}$')
    revision: str = Field(pattern=r'^[a-f0-9]{64}$')


class Goal(Strict):
    name: str = Field(min_length=1, max_length=100)
    unit: str = Field(max_length=40)
    mode: GoalMode
    limit: Num | None = None
    source: StudySource | None = None

    @model_validator(mode='after')
    def threshold(self):
        if (self.mode in COMPARATORS) != (self.limit is not None):
            raise ValueError('Only a threshold goal needs a limit')
        return self


class Sweep(Strict):
    target: Id | None = None
    field: str = Field(max_length=40)
    count: int = Field(strict=True, ge=2, le=50)
    values: list[Num] = Field(default_factory=list, max_length=50)
    objective: str = Field('', max_length=400)
    constraint: str = Field('', max_length=400)


def check_value(keys, key, value):
    if key not in keys:
        raise ValueError(f'Field {key} is not available for this target')
    lo, gt, hi = FIELDS[key][3:]
    if value is not None and ((lo is not None and value < lo) or (gt is not None and value <= gt)
                              or (hi is not None and value > hi)):
        raise ValueError(f'Invalid range for {key}')


class Design(Strict):
    brief: str = Field('', max_length=2000)
    extra_sketch_ids: list[Annotated[str, Field(pattern=r'^ga_[a-f0-9]{32}$')]] = Field(default_factory=list, max_length=7)
    sketch_id: str | None = Field(None, pattern=r'^ga_[a-f0-9]{32}$')
    model: Literal['general', 'channel', 'mixer', 'backward_step', 'cht_two_layer', 'cooling', 'car_aero', 'urban', 'fire']
    values: dict[str, Num] = Field(default_factory=dict, max_length=12)
    objects: list[Component] = Field(default_factory=list, max_length=40)
    materials: str = Field('', max_length=600)
    boundaries: str = Field('', max_length=600)
    physics: str = Field('', max_length=600)
    sweep: Sweep | None = None
    goals: list[Goal] = Field(default_factory=list, max_length=12)

    @model_validator(mode='after')
    def consistent(self):
        if self.extra_sketch_ids and (not self.sketch_id or
                len(set([self.sketch_id, *self.extra_sketch_ids])) != 1 + len(self.extra_sketch_ids)):
            raise ValueError('Choose a primary sketch and distinct additional sketches')
        if len({g.name.casefold() for g in self.goals}) != len(self.goals):
            raise ValueError('Use distinct engineering goal names')
        spec = CATALOG['models'][self.model]
        allowed = {None: spec['fields']}
        for key, value in self.values.items():
            check_value(allowed[None], key, value)
        for obj in self.objects:
            if obj.id in allowed or obj.kind not in spec['kinds']:
                raise ValueError('Use distinct IDs and object types supported by the model')
            allowed[obj.id] = CATALOG['objects'][obj.kind]['fields']
            for key, value in obj.values.items():
                check_value(allowed[obj.id], key, value)
        s = self.sweep
        if s:
            if s.target not in allowed or s.field in COORDS:
                raise ValueError('Choose an existing object or a model parameter')
            check_value(allowed[s.target], s.field, None)
            if s.values and (len(set(s.values)) != s.count or len(s.values) != s.count):
                raise ValueError('Enter one distinct value per design point or leave all values open')
            for n in s.values:
                check_value(allowed[s.target], s.field, n)
        if len(self.model_dump_json()) > 16000:
            raise ValueError('Keep the design within 16,000 characters')
        return self


def design_rows(design):
    rows = [('Scenario', MODELS[design['model']][0])]
    if design.get('brief'):
        rows.append(('Engineering request', design['brief']))
    if design.get('sketch_id'):
        for i, key in enumerate([design['sketch_id'], *design.get('extra_sketch_ids', [])], 1):
            rows.append((f'Plan sketch {i}', key))
    def values(label, entries):
        rows.extend((label + FIELDS[k][0], f'{v:g} {FIELDS[k][2]}') for k, v in entries.items())
    values('', design['values'])
    for goal in design.get('goals', []):
        target = COMPARATORS.get(goal['mode'], goal['mode'])
        if goal.get('limit') is not None:
            target += ' ' + str(goal['limit'])
        target += ' ' + goal['unit']
        if source := goal.get('source'):
            target += f" · {source['study']}/{source['metric']} @ {source['revision'][:12]}"
        rows.append(('Goal · ' + goal['name'], target.strip()))
    for item in design['objects']:
        label = f"{item['name']} ({item['id']})"
        rows.append((label, OBJECTS[item['kind']][0] + ' ' + item['note']))
        values(label + ' · ', item['values'])
    for k in ['materials', 'physics', 'boundaries']:
        if design.get(k):
            rows.append((k.title(), design[k]))
    if s := design.get('sweep'):
        rows.extend([('Design points', f"{s['count']} × {s['target'] or 'model'} · {FIELDS[s['field']][0]}"),
                     ('Values', (', '.join(map(str, s['values'])) or 'To specify') + ' ' + FIELDS[s['field']][2]),
                     ('Objective', s['objective']), ('Constraint', s['constraint'])])
    return rows
