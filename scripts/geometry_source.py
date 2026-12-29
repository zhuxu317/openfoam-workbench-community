"""Bounded CAD construction statements interpreted without Python exec or file access."""
from __future__ import annotations

import ast
from collections.abc import Mapping
import enum
import math
from itertools import islice
import operator
import re
from types import MappingProxyType

CONSTRUCTORS = ('Box Cylinder Sphere Cone Torus Wedge Rectangle RectangleRounded Circle Ellipse Polygon RegularPolygon '
                'Polyline Line CenterArc ThreePointArc RadiusArc Spline Bezier BuildPart BuildSketch BuildLine '
                'Pos Rot Location Plane Axis Vector Compound Part Sketch Wire Face Edge Vertex '
                'extrude revolve loft sweep fillet chamfer offset mirror split make_face make_hull add scale thicken').split()
ENUMS = 'Align Mode GeomType SortBy CenterOf Keep Transition Kind Side'.split()
ATTRIBUTES = set(('part sketch line faces edges vertices solids wires shells children center normal_at length volume area radius '
                  'position direction location orientation moved move rotate scale translate clean fillet chamfer '
                  'fuse cut intersect filter_by filter_by_position sort_by sort_by_distance group_by '
                  'bounding_box min max size to_tuple offset X Y Z XY XZ YZ YX ZX ZY label geom_type').split())
NODES = (ast.Module, ast.Assign, ast.AugAssign, ast.Expr, ast.With, ast.withitem, ast.For, ast.If, ast.Pass,
         ast.Name, ast.Constant, ast.Tuple, ast.List, ast.Dict, ast.Attribute, ast.Call, ast.keyword,
         ast.Subscript, ast.Slice, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
         ast.ListComp, ast.DictComp, ast.comprehension, ast.JoinedStr, ast.FormattedValue,
         ast.ImportFrom, ast.Import, ast.alias, ast.Load, ast.Store,
         ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.BitAnd, ast.BitOr,
         ast.UAdd, ast.USub, ast.Not, ast.And, ast.Or, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)


class SourceError(ValueError):
    pass


def validate_source(source):
    if not isinstance(source, str) or not source.strip() or len(source.encode()) > 64000:
        raise SourceError('CAD source must contain 1–64000 UTF-8 bytes')
    try:
        tree = ast.parse(source, mode='exec')
    except SyntaxError as error:
        raise SourceError(f'Line {error.lineno}: {error.msg}') from error
    except RecursionError as error:
        raise SourceError('CAD source nesting is too deep') from error
    nodes = list(ast.walk(tree))
    if len(nodes) > 5000:
        raise SourceError('CAD source is too complex')
    for node in nodes:
        if not isinstance(node, NODES):
            raise SourceError(f'Line {getattr(node, "lineno", 1)}: unsupported CAD statement {type(node).__name__}')
        if isinstance(node, (ast.Name, ast.Attribute)) and (node.id if isinstance(node, ast.Name) else node.attr).startswith('_'):
            raise SourceError('Private names and attributes are not CAD source interfaces')
        if isinstance(node, ast.Import) and any(alias.name not in {'build123d', 'math'} for alias in node.names):
            raise SourceError('Only the controlled build123d and math namespaces may be imported')
        if isinstance(node, ast.ImportFrom) and (node.level or node.module not in {'build123d', 'math'}):
            raise SourceError('Only the controlled build123d and math namespaces may be imported')
        if isinstance(node, ast.Call) and (any(isinstance(arg, ast.Starred) for arg in node.args) or any(kw.arg is None or kw.arg.startswith('_') for kw in node.keywords)):
            raise SourceError('Expanded/private call arguments are unsupported')
        if isinstance(node, ast.FormattedValue) and (node.format_spec is not None or node.conversion != -1):
            raise SourceError('CAD labels use simple f-strings without conversion/format specifications')
        if isinstance(node, ast.comprehension) and node.is_async:
            raise SourceError('Async CAD source is unsupported')
    return tree


class Call:
    def __init__(self, function): self.function = function


class Namespace:
    def __init__(self, members): self.members = members


class Parameters(Mapping):
    def __init__(self, values): self.values = values; self.used = set()
    def __getitem__(self, key): self.used.add(key); return self.values[key]
    def __iter__(self): return iter(self.values)
    def __len__(self): return len(self.values)


class Interpreter:
    def __init__(self, kernel, parameters, inputs):
        self.kernel = kernel
        self.steps = 0
        self.parameters = Parameters(parameters)
        self.cad = {name: Call(getattr(kernel, name)) for name in CONSTRUCTORS if hasattr(kernel, name)}
        self.cad.update({name: getattr(kernel, name) for name in ENUMS if hasattr(kernel, name)})
        self.math = {name: Call(getattr(math, name)) for name in ['sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'atan2', 'sqrt', 'radians', 'degrees', 'ceil', 'floor', 'hypot']}
        self.math.update(pi=math.pi, tau=math.tau, e=math.e)
        self.env = {**self.cad, **self.math, 'params': self.parameters, 'inputs': MappingProxyType(inputs),
                    'range': Call(self.range), 'len': Call(len), 'int': Call(int), 'float': Call(float),
                    'abs': Call(abs), 'min': Call(min), 'max': Call(max), 'enumerate': Call(enumerate)}
        self.reserved = set(self.env)

    @staticmethod
    def range(*args):
        result = range(*args)
        if len(result) > 1000: raise SourceError('CAD loops are limited to 1000 items')
        return result

    def tick(self):
        self.steps += 1
        if self.steps > 50000: raise SourceError('CAD source statement budget exceeded')

    def iterable(self, value):
        try:
            result = list(islice(value, 10001))
        except TypeError as error:
            raise SourceError('Expected a CAD collection') from error
        if len(result) > 10000: raise SourceError('CAD collections are limited to 10000 items')
        return result

    def assign(self, target, value):
        if isinstance(target, ast.Name):
            if target.id in self.reserved: raise SourceError('Cannot replace controlled CAD inputs/functions')
            self.env[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            values = self.iterable(value)
            if len(values) != len(target.elts): raise SourceError('Assignment lengths differ')
            for item, part in zip(target.elts, values): self.assign(item, part)
        elif isinstance(target, ast.Subscript):
            container, key = self.value(target.value), self.value(target.slice)
            if not isinstance(container, (dict, list)): raise SourceError('Only local CAD collections may be edited')
            container[key] = value
        elif isinstance(target, ast.Attribute) and target.attr == 'label':
            shape = self.value(target.value)
            if not isinstance(shape, self.kernel.Shape) or not isinstance(value, str) or len(value) > 200:
                raise SourceError('Labels require a CAD shape and at most 200 characters')
            shape.label = value
        else: raise SourceError('Unsupported CAD assignment target')

    def attribute(self, value, name):
        if isinstance(value, Namespace):
            if name not in value.members: raise SourceError('Unavailable controlled CAD function: ' + name)
            return value.members[name]
        if isinstance(value, Call): value = value.function
        if isinstance(value, type) and issubclass(value, enum.Enum):
            if name not in value.__members__: raise SourceError('Unknown CAD enumeration value')
            return value.__members__[name]
        if isinstance(value, enum.Enum) and name in {'name', 'value'}: return getattr(value, name)
        if isinstance(value, (dict, Mapping)) and name in {'items', 'keys', 'values', 'get'}:
            return Call(getattr(value, name))
        classes = tuple(getattr(self.kernel, key) for key in ['Shape', 'ShapeList', 'Builder', 'Plane', 'Axis', 'Location', 'Vector', 'BoundBox'] if hasattr(self.kernel, key))
        static = any(value is getattr(self.kernel, key) for key in ['Plane', 'Axis'])
        if name not in ATTRIBUTES or (not static and not isinstance(value, classes)):
            raise SourceError('Unsupported CAD attribute: ' + name)
        item = getattr(value, name)
        return Call(item) if callable(item) else item

    def comprehension(self, node):
        result = [] if isinstance(node, ast.ListComp) else {}
        def collect(index):
            if index == len(node.generators):
                if isinstance(result, list): result.append(self.value(node.elt))
                else: result[self.value(node.key)] = self.value(node.value)
                if len(result) > 10000: raise SourceError('CAD collection is too large')
                return
            generator = node.generators[index]
            for item in self.iterable(self.value(generator.iter)):
                self.assign(generator.target, item)
                if all(self.value(condition) for condition in generator.ifs): collect(index + 1)
        collect(0)
        return result

    def value(self, node):
        self.tick()
        if isinstance(node, ast.Constant):
            if not isinstance(node.value, (int, float, str, bool, type(None))): raise SourceError('Unsupported CAD literal')
            if isinstance(node.value, (int, float)) and (not math.isfinite(node.value) or abs(node.value) > 1e8): raise SourceError('CAD numeric literal is too large')
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in self.env: raise SourceError('Unknown CAD name: ' + node.id)
            return self.env[node.id]
        if isinstance(node, ast.List): return [self.value(item) for item in node.elts]
        if isinstance(node, ast.Tuple): return tuple(self.value(item) for item in node.elts)
        if isinstance(node, ast.Dict):
            if any(key is None for key in node.keys): raise SourceError('Expanded CAD dictionaries are unsupported')
            return {self.value(key): self.value(value) for key, value in zip(node.keys, node.values)}
        if isinstance(node, ast.Attribute): return self.attribute(self.value(node.value), node.attr)
        if isinstance(node, ast.Slice): return slice(*(self.value(item) if item else None for item in (node.lower, node.upper, node.step)))
        if isinstance(node, ast.Subscript):
            container = self.value(node.value)
            if not isinstance(container, (Mapping, list, tuple, str, self.kernel.ShapeList)): raise SourceError('Unsupported CAD indexing')
            return container[self.value(node.slice)]
        if isinstance(node, ast.Call):
            function = self.value(node.func)
            if not isinstance(function, Call): raise SourceError('Only declared CAD calls are available')
            return function.function(*[self.value(item) for item in node.args], **{item.arg: self.value(item.value) for item in node.keywords})
        if isinstance(node, ast.BinOp):
            left, right = self.value(node.left), self.value(node.right)
            if isinstance(node.op, ast.Pow) and (not isinstance(right, (int, float)) or abs(right) > 20): raise SourceError('CAD exponent is too large')
            if isinstance(node.op, ast.Mult):
                collection, count = (left, right) if isinstance(left, (str, list, tuple)) else (right, left)
                if isinstance(collection, (str, list, tuple)) and (not isinstance(count, int) or len(collection) * max(count, 0) > 10000): raise SourceError('CAD collection repetition is too large')
            operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.BitAnd: operator.and_, ast.BitOr: operator.or_}
            return operations[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp): return {ast.UAdd: operator.pos, ast.USub: operator.neg, ast.Not: operator.not_}[type(node.op)](self.value(node.operand))
        if isinstance(node, ast.BoolOp):
            for item in node.values:
                result = self.value(item)
                if (isinstance(node.op, ast.And) and not result) or (isinstance(node.op, ast.Or) and result): return result
            return result
        if isinstance(node, ast.Compare):
            left = self.value(node.left)
            operations = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}
            for operation, expression in zip(node.ops, node.comparators):
                right = self.value(expression)
                if not operations[type(operation)](left, right): return False
                left = right
            return True
        if isinstance(node, ast.IfExp): return self.value(node.body if self.value(node.test) else node.orelse)
        if isinstance(node, (ast.ListComp, ast.DictComp)): return self.comprehension(node)
        if isinstance(node, ast.JoinedStr):
            parts = [self.value(item) for item in node.values]
            if any(not isinstance(item, (str, int, float, bool)) for item in parts): raise SourceError('CAD labels use text/numbers only')
            result = ''.join(map(str, parts))
            if len(result) > 1000: raise SourceError('CAD label is too long')
            return result
        if isinstance(node, ast.FormattedValue): return self.value(node.value)
        raise SourceError('Unsupported CAD expression: ' + type(node).__name__)

    def statements(self, statements):
        for node in statements:
            self.tick()
            try:
                if isinstance(node, ast.Assign):
                    value = self.value(node.value)
                    for target in node.targets: self.assign(target, value)
                elif isinstance(node, ast.AugAssign):
                    if not isinstance(node.target, ast.Name): raise SourceError('Augmented assignment requires a local CAD name')
                    self.assign(node.target, self.value(ast.BinOp(left=node.target, op=node.op, right=node.value)))
                elif isinstance(node, ast.Expr): self.value(node.value)
                elif isinstance(node, ast.If): self.statements(node.body if self.value(node.test) else node.orelse)
                elif isinstance(node, ast.For):
                    for item in self.iterable(self.value(node.iter)):
                        self.assign(node.target, item); self.statements(node.body)
                    self.statements(node.orelse)
                elif isinstance(node, ast.With):
                    if len(node.items) != 1: raise SourceError('Use nested CAD contexts')
                    context = self.value(node.items[0].context_expr)
                    if not isinstance(context, (self.kernel.BuildPart, self.kernel.BuildSketch, self.kernel.BuildLine)): raise SourceError('Unsupported CAD context')
                    with context as entered:
                        if node.items[0].optional_vars: self.assign(node.items[0].optional_vars, entered)
                        self.statements(node.body)
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    if isinstance(node, ast.Import):
                        for item in node.names: self.assign(ast.Name(id=item.asname or item.name), Namespace(self.cad if item.name == 'build123d' else self.math))
                    else:
                        available = self.cad if node.module == 'build123d' else self.math
                        for item in node.names:
                            if item.name == '*': continue
                            if item.name not in available: raise SourceError('Unavailable controlled CAD import: ' + item.name)
                            name = item.asname or item.name
                            if name == item.name: continue
                            self.assign(ast.Name(id=name), available[item.name])
                elif not isinstance(node, ast.Pass): raise SourceError('Unsupported CAD statement')
            except SourceError: raise
            except Exception as error:
                raise SourceError(f'Line {node.lineno}: {error}') from error


def evaluate_source(source, parameters, inputs):
    import build123d
    interpreter = Interpreter(build123d, parameters, inputs)
    interpreter.statements(validate_source(source).body)
    result = interpreter.env.get('result')
    if isinstance(result, build123d.Shape): result = {'model': result}
    if not isinstance(result, dict) or not 0 < len(result) <= 100 or any(not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', key) or not isinstance(shape, build123d.Shape) for key, shape in result.items()):
        raise SourceError('CAD source must assign result to a Shape or at most 100 named Shapes')
    unused = set(parameters) - interpreter.parameters.used
    if unused: raise SourceError('Unused source parameters: ' + ', '.join(sorted(unused)))
    return result
