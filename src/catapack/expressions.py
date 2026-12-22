"""Small, safe CataComb expression compiler. No Python evaluation or execution."""
from __future__ import annotations

from dataclasses import dataclass
import re

import numpy as np
import pandas as pd
from astropy import units as u

from .associations import CombinationError
from .photometry import combine_photometry


STATISTICS = {"AVE": "value", "WAVE": "value", "STDEV": "scatter", "STERR": "error",
              "WSTDEV": "scatter", "WSTERR": "error", "CHI2R": "chi2_reduced"}
# Statistics accepting (or deriving) per-measurement uncertainties.
WEIGHTED = {"WAVE", "WSTDEV", "WSTERR", "CHI2R"}
# Combine the measurements of one object; arithmetic inside their arguments applies catalog by catalog.
REDUCTIONS = set(STATISTICS) | {"COUNT", "MEDIAN", "MIN", "MAX", "SUM", "QSUM", "NMAD"}
SCALAR_FUNCTIONS = {"LOG", "LOG2", "LOG10", "EXP", "SQRT", "ABS", "C_SIGN"}
FUNCTIONS = REDUCTIONS | SCALAR_FUNCTIONS
ARITHMETIC = {"+", "-", "*", "/", "^", "e", "l"}
TOKEN = re.compile(r"\s*(?:(?P<number>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)|"
                   r"(?P<band>@(?:`[^`]+`|[A-Za-z0-9.]+(?:_[A-Za-z0-9.]+)*)(?:_\[[0-9,\-]+\])?)|"
                   r"(?P<nameset>\{[^{}]*\}(?:_\[[0-9,\-]+\])?)|"
                   r"(?P<name>[A-Za-z_][A-Za-z0-9_.]*(?:\[[0-9,\-]+\])?)|"
                   r"(?P<quoted>`[^`]+`)|(?P<op>\&\&|\|\||!=|==|<=|>=|[+*/^(),:!<>=\-]))")


def error_like(value, candidate):
    """Whether candidate is named like the uncertainty of value (legacy next-column convention)."""
    v, c = value.lower(), candidate.lower()
    return (c in (f"e{v}", f"e_{v}", f"err{v}", f"err_{v}", f"{v}err", f"{v}_err", f"{v}_error", f"sig{v}",
                  f"sig_{v}", f"{v}_sig", f"s{v}") or any(tag in c for tag in ("err", "sig", "unc", "rms")))


def file_numbers(text, count):
    result = []
    for part in text.split(","):
        ends = part.split("-")
        if not all(x.isdigit() for x in ends) or len(ends) > 2:
            raise CombinationError(f"Invalid catalog range [{text}].")
        lo, hi = int(ends[0]), int(ends[-1])
        if lo < 1 or hi < lo or hi > count:
            raise CombinationError(f"Catalog range [{text}] outside 1..{count}.")
        result.extend(range(lo, hi+1))
    if len(set(result)) != len(result):
        raise CombinationError(f"Repeated catalog in [{text}].")
    return result


class Parser:
    """Pratt parser. The historical power operator is left associative."""
    precedence = {",": 1, "||": 2, "&&": 3, "=": 4, "==": 4, "!=": 4,
                  "<": 4, ">": 4, "<=": 4, ">=": 4, "+": 5, "-": 5,
                  "*": 6, "/": 6, "l": 7, "^": 8, "e": 8}

    def __init__(self, expression):
        if not isinstance(expression, str) or not expression.strip() or len(expression) > 16384:
            raise CombinationError("Expression must contain 1..16384 characters.")
        self.expression, self.tokens, pos = expression, [], 0
        while pos < len(expression):
            if not expression[pos:].strip():
                break
            found = TOKEN.match(expression, pos)
            if not found:
                raise CombinationError(f"Unexpected character at position {pos+1}: {expression[pos:pos+20]!r}.")
            self.tokens.append((found.lastgroup, found.group(found.lastgroup), found.start(found.lastgroup)))
            pos = found.end()
        if len(self.tokens) > 1024:
            raise CombinationError("Expression has too many tokens.")
        self.tokens.append(("end", "", len(expression)))
        self.index = 0

    def pop(self):
        token = self.tokens[self.index]
        self.index += 1
        return token

    def expect(self, value):
        if self.tokens[self.index][1] != value:
            self.error(f"Expected {value!r}")
        self.pop()

    def error(self, message):
        raise CombinationError(f"{message} at position {self.tokens[self.index][2]+1} in {self.expression!r}.")

    def parse(self, minimum=0, depth=0):
        if depth > 60:
            self.error("Expression nesting too deep")
        kind, text, pos = self.pop()
        if text in ("+", "-", "!", "!="):
            node = ("unary", "!" if text == "!=" else text, self.parse(9, depth+1))
        elif text == "(":
            node = self.parse(0, depth+1)
            self.expect(")")
        elif kind == "number":
            value = float(text)
            if not np.isfinite(value):
                raise CombinationError(f"Nonfinite literal at position {pos+1}.")
            node = ("number", value)
        elif kind in ("band", "nameset"):
            node = (kind, text)
        elif kind in ("name", "quoted"):
            if self.tokens[self.index][1] == "(" and kind == "name":
                name = text.upper()
                if name not in FUNCTIONS:
                    raise CombinationError(f"Unknown function {text!r} at position {pos+1}.")
                self.pop()
                values = self.parse(0, depth+1)
                errors = None
                if self.tokens[self.index][1] == ":":
                    self.pop()
                    errors = self.parse(0, depth+1)
                self.expect(")")
                node = ("function", name, values, errors)
            else:
                node = ("symbol", text.strip("`"))
        else:
            raise CombinationError(f"Expected a value at position {pos+1} in {self.expression!r}.")
        while True:
            op = self.tokens[self.index][1]
            priority = self.precedence.get(op, -1)
            if priority < minimum:
                break
            self.pop()
            right = self.parse(priority+1, depth+1)
            node = ("binary", op, node, right)
        return node

    def compile(self):
        node = self.parse()
        if self.tokens[self.index][0] != "end":
            self.error("Unexpected token")
        return node


@dataclass
class Value:
    data: np.ndarray
    unit: object = None
    literal: bool = False
    identifier: bool = False
    parse_text: bool = False
    error: np.ndarray | None = None


def valid(data):
    if data.dtype.kind in "fciub":
        return np.isfinite(data)
    return ~pd.isna(data)


class ExpressionPlan:
    def __init__(self, expression, associations, *, selection=False, uncertainties=None):
        """uncertainties maps a measurement column name to its uncertainty column name, in every
        catalog that has both; Column roles (magnitude → uncertainty) apply first."""
        self.expression = expression
        self.associations = associations
        self.aliases = list(associations.catalogs)
        self.references = set()
        #: True when the expression depends on the position of the catalogs (mag_2, mag_[1,3], NS, "1 && 2").
        self.uses_numbers = False
        self.warnings = []
        self.error_map = {}
        for alias, cat in associations.catalogs.items():
            roles = cat.metadata.get("gui_column_roles") or {}
            value, error = roles.get("magnitude"), roles.get("error")
            if value and error and value in cat.table and error in cat.table:
                self.error_map[(alias, value)] = (alias, error)
        for value, error in (uncertainties or {}).items():
            for alias, cat in associations.catalogs.items():
                if value in cat.table and error in cat.table:
                    self.error_map[(alias, value)] = (alias, error)
        node = Parser(expression).compile()
        if selection:
            node = self._presence_atoms(node)
        self.node = self._resolve(node)
        self.output_dtype = self._dtype(self.node)
        keys = self._differentiable(self.node)
        # A propagated uncertainty (output column <name>_ERR) needs every contributing measurement's error.
        self.propagates = bool(keys) and all(k in self.error_map for k in keys)
        if self.propagates:
            for key in keys:
                self.references.add(self.error_map[key])

    def _dtype(self, node):
        """Choose a stable physical output type before examining any block."""
        kind = node[0]
        if kind == "column":
            series = self.associations.catalogs[node[1]].table[node[2]]
            dtype = series.dtype
            if pd.api.types.is_bool_dtype(dtype):
                return "boolean"
            if pd.api.types.is_integer_dtype(dtype):
                return "UInt64" if dtype.kind == "u" else "Int64"
            if pd.api.types.is_float_dtype(dtype):
                return "float64"
            if dtype == object:
                values = series.dropna()
                if len(values) and all(isinstance(v, (bool, np.bool_)) for v in values):
                    return "boolean"
                if len(values) and all(isinstance(v, (int, np.integer)) for v in values):
                    return "UInt64" if min(values) >= 0 and max(values) > np.iinfo(np.int64).max else "Int64"
                if len(values) and all(isinstance(v, (int, float, np.number)) for v in values):
                    return "float64"
            if pd.api.types.is_string_dtype(dtype) and all(isinstance(v, str) for v in series.dropna()):
                return "string"
            raise CombinationError(f"Unsupported scalar type for {node[1]}.{node[2]}: {dtype}.")
        if kind == "list":
            types = {self._dtype(child) for child in node[1]}
            if types <= {"Int64", "UInt64", "float64", "boolean"}:
                known = []
                for child in node[1]:
                    if child[0] == "column":
                        unit = self.associations.catalogs[child[1]].metadata.get("units", {}).get(child[2])
                        if unit:
                            known.append(u.Unit(unit))
                if known:
                    try:
                        if any(unit.to(known[0]) != 1 for unit in known[1:]):
                            return "float64"
                    except u.UnitConversionError as exc:
                        raise CombinationError("Fallback columns have incompatible units.") from exc
            if len(types) == 1:
                return next(iter(types))
            if types <= {"Int64", "UInt64", "boolean"}:
                if "Int64" in types and "UInt64" in types:
                    raise CombinationError("Fallback mixes signed and unsigned integers; normalize the input schema explicitly.")
                return "UInt64" if "UInt64" in types else "Int64"
            if types <= {"Int64", "UInt64", "float64", "boolean"}:
                return "float64"
            raise CombinationError("Fallback list mixes numeric and textual quantities.")
        if kind == "special":
            if node[1] == "ID" or (node[1] == "NS" and len(self.aliases) > 64):
                return "string"
            return "UInt64" if node[1] == "NS" and len(self.aliases) == 64 else "Int64"
        if kind == "presence" or (kind == "binary" and node[1] in ("&&", "||", "=", "==", "!=", "<", ">", "<=", ">=")) or (kind == "unary" and node[1] == "!"):
            return "boolean"
        if kind == "function" and node[1] == "COUNT":
            return "Int64"
        return "float64"

    def _columns(self, alias):
        """Column names of the source of a catalog, in its order, even when only some were read."""
        known = getattr(self.associations, "columns", None)
        return list(known[alias] if known else self.associations.catalogs[alias].table.columns)

    def _numbers(self, text):
        self.uses_numbers = True
        return file_numbers(text, len(self.aliases))

    def _presence_atoms(self, node):
        # In legacy logical expressions, a bare integer means membership in
        # that numbered catalog, not a truthy constant. Numeric thresholds
        # inside comparisons/arithmetic remain ordinary numbers.
        if node[0] == "number":
            number = node[1]
            self.uses_numbers = True
            if not number.is_integer() or not 1 <= number <= len(self.aliases):
                raise CombinationError("A bare presence filter number must name an existing catalog (1-based).")
            return ("presence", 1, (self.aliases[int(number)-1],))
        if node[0] == "binary" and node[1] in ("&&", "||"):
            return ("binary", node[1], self._presence_atoms(node[2]), self._presence_atoms(node[3]))
        if node[0] == "unary" and node[1] == "!":
            return ("unary", "!", self._presence_atoms(node[2]))
        return node

    def _range(self, text):
        found = re.fullmatch(r"(.*?)(?:_\[([0-9,\-]+)\])?", text, re.S)
        if found[2]:
            return found[1], self._numbers(found[2]), True
        return found[1], list(range(1, len(self.aliases)+1)), False

    def _band(self, text):
        """@label: the magnitude column whose Column roles declare this band label, in every catalog."""
        label, numbers, explicit = self._range(text[1:])
        label = label.strip("`").strip()
        nodes = []
        for number in numbers:
            alias = self.aliases[number-1]
            cat = self.associations.catalogs[alias]
            roles = cat.metadata.get("gui_column_roles") or {}
            if str(roles.get("band", "")).strip().casefold() == label.casefold() and roles.get("magnitude") in cat.table:
                nodes.append(self._column(alias, roles["magnitude"]))
            elif explicit:
                raise CombinationError(f"Catalog {alias} declares no band {label!r} in Column roles.")
        if not nodes:
            raise CombinationError(f"No catalog declares the band {label!r} in Column roles (Band / system label).")
        return nodes[0] if len(nodes) == 1 else ("list", tuple(nodes))

    def _nameset(self, text):
        """{a,b,c}: in every catalog, the first of these column names that exists."""
        body, numbers, explicit = self._range(text)
        names = [n.strip().strip("`") for n in body.strip()[1:-1].split(",") if n.strip()]
        if not names:
            raise CombinationError("A name set {…} needs at least one column name.")
        nodes = []
        for number in numbers:
            alias = self.aliases[number-1]
            table = self.associations.catalogs[alias].table
            column = next((n for n in names if n in table), None)
            if column is not None:
                nodes.append(self._column(alias, column))
            elif explicit:
                raise CombinationError(f"Catalog {alias} has none of the columns {{{', '.join(names)}}}.")
        if not nodes:
            raise CombinationError(f"No catalog has any of the columns {{{', '.join(names)}}}.")
        return nodes[0] if len(nodes) == 1 else ("list", tuple(nodes))

    @staticmethod
    def _catalogs_of(node):
        if node[0] == "column":
            return {node[1]}
        found = set()
        for child in node[1:]:
            if isinstance(child, tuple):
                if child and isinstance(child[0], str):
                    found |= ExpressionPlan._catalogs_of(child)
                else:
                    for item in child:
                        if isinstance(item, tuple):
                            found |= ExpressionPlan._catalogs_of(item)
        return found

    def _pair(self, a, b):
        """Pair two per-catalog element lists by catalog (else by position)."""
        if len(a) == 1:
            return [(a[0], y) for y in b]
        if len(b) == 1:
            return [(x, b[0]) for x in a]
        ka = [self._catalogs_of(x) for x in a]
        kb = [self._catalogs_of(y) for y in b]
        if all(len(k) == 1 for k in ka+kb):
            ka, kb = [next(iter(k)) for k in ka], [next(iter(k)) for k in kb]
            if len(set(ka)) == len(ka) and len(set(kb)) == len(kb):
                index = dict(zip(kb, b))
                pairs = [(x, index[k]) for x, k in zip(a, ka) if k in index]
                if not pairs:
                    raise CombinationError("These per-catalog lists have no catalog in common.")
                return pairs
        if len(a) != len(b):
            raise CombinationError("Lists of different lengths cannot be combined catalog by catalog.")
        return list(zip(a, b))

    def _elements(self, node):
        """Per-catalog elements of a reduction argument: arithmetic on lists applies element by element."""
        kind = node[0]
        if kind == "list":
            return [e for item in node[1] for e in self._elements(item)]
        if kind == "binary" and node[1] in ARITHMETIC:
            a, b = self._elements(node[2]), self._elements(node[3])
            if len(a) == 1 and len(b) == 1:
                return [node]
            return [("binary", node[1], x, y) for x, y in self._pair(a, b)]
        if kind == "unary" and node[1] in ("+", "-"):
            return [("unary", node[1], e) for e in self._elements(node[2])]
        if kind == "function" and node[1] in SCALAR_FUNCTIONS:
            return [("function", node[1], e, None) for e in self._elements(node[2])]
        return [node]

    def _differentiable(self, node):
        """Measurement columns an output depends on smoothly, or None if it has no uncertainty."""
        kind = node[0]
        if kind == "number":
            return set()
        if kind == "column":
            return {(node[1], node[2])}
        if kind == "list":
            parts = [self._differentiable(n) for n in node[1]]
        elif kind == "unary" and node[1] in ("+", "-"):
            parts = [self._differentiable(node[2])]
        elif kind == "binary" and node[1] in ARITHMETIC:
            parts = [self._differentiable(node[2]), self._differentiable(node[3])]
        elif kind == "function" and (node[1] in SCALAR_FUNCTIONS or
                                     node[1] in ("AVE", "WAVE", "MEDIAN", "MIN", "MAX", "SUM", "QSUM")):
            parts = [self._differentiable(n) for n in self.flatten(node[2])]
        else:
            return None
        if any(part is None for part in parts):
            return None
        return set().union(*parts)

    def _column(self, alias, column):
        if alias not in self.associations.catalogs or column not in self.associations.catalogs[alias].table:
            raise CombinationError(f"Unknown column {alias}.{column} in {self.expression!r}.")
        self.references.add((alias, column))
        return ("column", alias, column)

    def _symbol(self, text):
        if text in ("ID", "NS", "N_PRESENT"):
            self.uses_numbers |= text == "NS"
            return ("special", text)
        presence = re.fullmatch(r"IN(\d+)(?:_\[([0-9,\-]+)\])?", text, re.I)
        if presence:
            numbers = self._numbers(presence[2]) if presence[2] else list(range(1, len(self.aliases)+1))
            threshold = int(presence[1])
            if threshold < 1 or threshold > len(numbers):
                raise CombinationError(f"Invalid presence threshold in {text!r}.")
            return ("presence", threshold, tuple(self.aliases[n-1] for n in numbers))
        if "." in text:
            alias, column = text.split(".", 1)
            return self._column(alias, column)
        match = re.fullmatch(r"(.+)_\[([0-9,\-]+)\]", text)
        explicit = False
        if match:
            label, numbers, explicit = match[1], self._numbers(match[2]), True
        else:
            # Exact physical names take precedence over a numeric suffix.
            exact = any(text in c.table for c in self.associations.catalogs.values())
            match = re.fullmatch(r"(.+)_(\d+)", text) if not exact else None
            if match:
                label, numbers, explicit = match[1], self._numbers(match[2]), True
            else:
                label, numbers = text, list(range(1, len(self.aliases)+1))
        nodes = []
        for number in numbers:
            alias = self.aliases[number-1]
            columns = self._columns(alias)
            ordinal = re.fullmatch(r"C(\d+)", label)
            if ordinal:
                n = int(ordinal[1])
                if n < 1 or n > len(columns):
                    raise CombinationError(f"Column ordinal {label} outside {alias}.")
                column = columns[n-1]
            else:
                column = label
            if column in columns:
                nodes.append(self._column(alias, column))
            elif explicit:
                raise CombinationError(f"Unknown column {alias}.{column} in {self.expression!r}.")
        if not nodes:
            raise CombinationError(f"Unknown symbol {text!r} in {self.expression!r}.")
        return nodes[0] if len(nodes) == 1 else ("list", tuple(nodes))

    @staticmethod
    def flatten(node):
        return list(node[1]) if node[0] == "list" else [node]

    def _resolve(self, node):
        kind = node[0]
        if kind == "symbol":
            return self._symbol(node[1])
        if kind == "band":
            return self._band(node[1])
        if kind == "nameset":
            return self._nameset(node[1])
        if kind == "binary":
            a, b = self._resolve(node[2]), self._resolve(node[3])
            if node[1] == ",":
                return ("list", tuple(self.flatten(a)+self.flatten(b)))
            return (kind, node[1], a, b)
        if kind == "unary":
            return (kind, node[1], self._resolve(node[2]))
        if kind == "function":
            name, values = node[1], self._resolve(node[2])
            errors = self._resolve(node[3]) if node[3] is not None else None
            if name in REDUCTIONS:
                elements = self._elements(values)
                values = elements[0] if len(elements) == 1 else ("list", tuple(elements))
                self._check_bands(name, elements)
            if errors is not None and name not in WEIGHTED:
                raise CombinationError(f"{name} does not accept an uncertainty list.")
            if errors is not None and len(self.flatten(values)) != len(self.flatten(errors)):
                raise CombinationError(f"{name}: values and uncertainty lists have different lengths.")
            if errors is not None:
                for item, error in zip(self.flatten(values), self.flatten(errors)):
                    if item[0] == "column" and error[0] == "column":
                        self.error_map[(item[1], item[2])] = (error[1], error[2])
            elif name in WEIGHTED:
                # Legacy convention: an uncertainty column right after the measurement, if it is named like one.
                for item in self.flatten(values):
                    if item[0] == "column" and (item[1], item[2]) not in self.error_map:
                        columns = self._columns(item[1])
                        index = columns.index(item[2])+1
                        if index < len(columns) and error_like(item[2], columns[index]):
                            self.error_map[(item[1], item[2])] = (item[1], columns[index])
            if name in WEIGHTED:  # the weights are read even when the result carries no uncertainty
                for item in self.flatten(values):
                    self.references.update(self.error_map[k] for k in self._differentiable(item) or () if k in self.error_map)
            return (kind, name, values, errors)
        return node

    def _check_bands(self, name, elements):
        """Warn when one reduction mixes magnitudes whose Column roles declare different bands."""
        bands = set()
        for item in elements:
            if item[0] == "column":
                roles = self.associations.catalogs[item[1]].metadata.get("gui_column_roles") or {}
                if roles.get("magnitude") == item[2] and str(roles.get("band", "")).strip():
                    bands.add(str(roles["band"]).strip())
        if len(bands) > 1:
            self.warnings.append(f"{name} combines different declared bands: {', '.join(sorted(bands))}.")

    def evaluate(self, start, stop, *, options=None):
        """Return (Value, diagnostics). Value.error holds the propagated uncertainty when available."""
        evaluator = Evaluator(self.associations, start, stop, options or {}, self.error_map)
        value = evaluator.run(self.node)
        if self.propagates:
            value.error = evaluator.uncertainty(self.node)
        return value, evaluator.diagnostics


class Evaluator:
    def __init__(self, associations, start, stop, options, error_map=None):
        self.associations, self.start, self.stop = associations, start, stop
        self.index = associations.indices.iloc[start:stop]
        self.n = len(self.index)
        self.options, self.cache, self.diagnostics = options, {}, {}
        self.error_map = error_map or {}

    def factors(self, values):
        """Unit conversion factor applied to each value by compatible()."""
        known = [v.unit for v in values if v.unit is not None and not v.literal]
        unit = known[0] if known else None
        return [value.unit.to(unit) if unit is not None and value.unit is not None else 1. for value in values]

    @staticmethod
    def _accumulate(total, gradient, scale):
        for key, derivative in gradient.items():
            term = np.where(scale != 0, derivative*scale, 0.)
            total[key] = total[key]+term if key in total else term

    def sigma_of(self, key):
        """Uncertainty of one measurement column, in the measurement's unit."""
        alias, column = self.error_map[key]
        error = self.run(("column", alias, column))
        value = self.run(("column",)+key)
        data = self.numeric(error)
        if value.unit is not None and error.unit is not None:
            data = data*error.unit.to(value.unit)
        return np.where(data > 0, data, np.nan)

    def uncertainty(self, node):
        """First-order propagated uncertainty, for independent measurement errors."""
        gradient = self.gradient(node)
        if gradient is None or any(key not in self.error_map for key in gradient):
            return None
        variance = np.zeros(self.n)
        for key, derivative in gradient.items():
            sigma = self.sigma_of(key)
            variance = variance+np.where(derivative != 0, (derivative*sigma)**2, 0.)
        return np.sqrt(variance)

    def gradient(self, node):
        """Derivatives of a node with respect to every measurement column, or None."""
        key = ("gradient", node)
        if key in self.cache:
            return self.cache[key]
        kind, result = node[0], None
        with np.errstate(all="ignore"):
            if kind == "number":
                result = {}
            elif kind == "column":
                result = {(node[1], node[2]): np.ones(self.n)}
            elif kind == "list":
                values = [self.run(n) for n in node[1]]
                taken, result = np.zeros(self.n, dtype=bool), {}
                for child, value, factor in zip(node[1], values, self.factors(values)):
                    part = self.gradient(child)
                    if part is None:
                        result = None; break
                    take = ~taken & valid(value.data)
                    self._accumulate(result, part, factor*take)
                    taken |= take
            elif kind == "unary" and node[1] in ("+", "-"):
                part = self.gradient(node[2])
                if part is not None:
                    result = {}
                    self._accumulate(result, part, np.full(self.n, -1. if node[1] == "-" else 1.))
            elif kind == "binary" and node[1] in ARITHMETIC:
                ga, gb = self.gradient(node[2]), self.gradient(node[3])
                if ga is not None and gb is not None:
                    a, b = self.run(node[2]), self.run(node[3])
                    x, y, op, result = self.numeric(a), self.numeric(b), node[1], {}
                    if op in ("+", "-"):
                        fa, fb = self.factors([a, b])
                        self._accumulate(result, ga, np.full(self.n, fa))
                        self._accumulate(result, gb, np.full(self.n, fb*(1. if op == "+" else -1.)))
                    elif op == "*":
                        self._accumulate(result, ga, y); self._accumulate(result, gb, x)
                    elif op == "/":
                        self._accumulate(result, ga, 1/y); self._accumulate(result, gb, -x/y**2)
                    elif op in ("^", "e"):
                        self._accumulate(result, ga, y*x**(y-1))
                        if gb:
                            self._accumulate(result, gb, x**y*np.log(x))
                    else:
                        self._accumulate(result, ga, 1/(x*np.log(y)))
                        if gb:
                            self._accumulate(result, gb, -np.log(x)/(y*np.log(y)**2))
            elif kind == "function" and node[1] in SCALAR_FUNCTIONS:
                part = self.gradient(node[2])
                if part is not None:
                    x = self.numeric(self.run(node[2]))
                    derivative = {"LOG": 1/x, "LOG2": 1/(x*np.log(2)), "LOG10": 1/(x*np.log(10)), "EXP": np.exp(x),
                                  "SQRT": .5/np.sqrt(x), "ABS": np.sign(x), "C_SIGN": -np.ones(self.n)}[node[1]]
                    result = {}
                    self._accumulate(result, part, derivative)
            elif kind == "function" and node[1] in ("AVE", "WAVE", "MEDIAN", "MIN", "MAX", "SUM", "QSUM"):
                self.run(node)
                items = ExpressionPlan.flatten(node[2])
                parts = [self.gradient(n) for n in items]
                if all(part is not None for part in parts):
                    weights, factors = self.cache[("weights", node)]
                    result = {}
                    for i, part in enumerate(parts):
                        self._accumulate(result, part, weights[:, i]*factors[i])
        self.cache[key] = result
        return result

    def _element_errors(self, node, items, unit):
        """Uncertainties of derived reduction elements, propagated from declared measurement errors."""
        if not all(self.gradient(item) is not None and all(k in self.error_map for k in self.gradient(item))
                   for item in items):
            return None
        return np.column_stack([self.uncertainty(item) for item in items])

    def numeric(self, value):
        if value.identifier:
            raise CombinationError("Arithmetic requires numeric columns; strings and IDs are not coerced to floats.")
        if value.parse_text:
            try:
                return pd.to_numeric(pd.Series(value.data), errors="raise").to_numpy(float, na_value=np.nan)
            except (ValueError, TypeError) as exc:
                raise CombinationError("Arithmetic requires numeric columns; this text column contains non-numeric values.") from exc
        if value.data.dtype.kind == "O":
            present = value.data[valid(value.data)]
            if all(isinstance(x, (int, float, bool, np.number)) for x in present):
                return np.array([np.nan if pd.isna(x) else float(x) for x in value.data])
        if value.data.dtype.kind not in "biuf":
            raise CombinationError("Arithmetic requires numeric columns; strings and IDs are not coerced to floats.")
        return value.data.astype(float, copy=False)

    def compatible(self, values):
        known = [v.unit for v in values if v.unit is not None and not v.literal]
        unit = known[0] if known else None
        output = []
        for value in values:
            data = value.data
            if unit is not None and value.unit is not None:
                try:
                    factor = value.unit.to(unit)
                    if factor != 1:
                        data = self.numeric(value)*factor
                except u.UnitConversionError as exc:
                    raise CombinationError(f"Incompatible units: {value.unit} and {unit}.") from exc
            elif unit is not None and not value.literal:
                raise CombinationError("Cannot combine a declared unit with an unknown unit; declare both input units.")
            output.append(data)
        return output, unit

    def truth(self, value):
        mask = valid(value.data)
        result = np.zeros(len(value.data), dtype=bool)
        if value.parse_text and not value.identifier:
            # Interpret each field independently so chunk size cannot change
            # selection. Other nonempty strings retain their text truth value.
            present = value.data[mask]
            text = np.array([str(v).lower() for v in present])
            numbers = pd.to_numeric(pd.Series(present), errors="coerce").to_numpy(float, na_value=np.nan)
            flags = present.astype(bool)
            numeric = ~np.isnan(numbers)
            flags[numeric] = np.isfinite(numbers[numeric]) & (numbers[numeric] != 0)
            flags[text == "true"] = True
            flags[text == "false"] = False
            result[mask] = flags
        else:
            result[mask] = value.data[mask].astype(bool)
        return result

    def run(self, node):
        if node in self.cache:
            return self.cache[node]
        kind = node[0]
        if kind == "number":
            result = Value(np.full(self.n, node[1]), literal=True)
        elif kind == "column":
            alias, column = node[1:]
            cat = self.associations.catalogs[alias]
            series, positions = cat.table[column], self.index[alias].to_numpy()
            present = positions >= 0
            if pd.api.types.is_integer_dtype(series):
                data = np.full(self.n, None, dtype=object)
                data[present] = series.iloc[positions[present]].to_numpy(dtype=object, na_value=None)
            elif pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
                data = np.full(self.n, np.nan)
                data[present] = series.iloc[positions[present]].to_numpy(float, na_value=np.nan)
                data[~np.isfinite(data)] = np.nan
            else:
                data = np.full(self.n, None, dtype=object)
                data[present] = series.iloc[positions[present]].to_numpy()
            unit = cat.metadata.get("units", {}).get(column)
            result = Value(data, u.Unit(unit) if unit else None, identifier=column == cat.id_column,
                           parse_text=bool(cat.metadata.get("preserve_text")))
        elif kind == "special":
            if node[1] == "ID":
                result = Value(self.index.index.to_numpy().astype(str), identifier=True)
            elif node[1] == "N_PRESENT":
                result = Value(self.index.ge(0).sum(axis=1).to_numpy())
            else:
                masks = np.zeros(self.n, dtype=object)
                for i, alias in enumerate(self.associations.catalogs):
                    masks += np.array([1 << i if p else 0 for p in self.index[alias].to_numpy() >= 0], dtype=object)
                if len(self.associations.catalogs) <= 64:
                    masks = np.asarray(masks, dtype=np.int64 if len(self.associations.catalogs) < 64 else np.uint64)
                else:
                    # Decimal strings preserve the complete mask in FITS/HDF5/
                    # Parquet, whose scalar integer types stop at 64 bits.
                    masks = np.array([str(x) for x in masks], dtype=object)
                result = Value(masks)
        elif kind == "presence":
            result = Value(self.index[list(node[2])].ge(0).sum(axis=1).to_numpy() >= node[1])
        elif kind == "list":
            values = [self.run(n) for n in node[1]]
            data, unit = self.compatible(values)
            out = data[0].copy()
            for other in data[1:]:
                missing = ~valid(out)
                out[missing] = other[missing]
            result = Value(out, unit, identifier=any(v.identifier for v in values),
                           parse_text=any(v.parse_text for v in values))
        elif kind == "unary":
            value = self.run(node[2])
            if node[1] == "!":
                data = ~self.truth(value)
                if not valid(value.data).all():
                    data = data.astype(object)
                    data[~valid(value.data)] = None
                result = Value(data)
            else:
                result = Value(self.numeric(value)*(-1 if node[1] == "-" else 1), value.unit, value.literal)
        elif kind == "binary":
            a, b = self.run(node[2]), self.run(node[3])
            op = node[1]
            if op in ("&&", "||"):
                result = Value(self.truth(a) & self.truth(b) if op == "&&" else self.truth(a) | self.truth(b))
            elif op in ("=", "==", "!=", "<", ">", "<=", ">="):
                (x, y), _ = self.compatible([a, b])
                numeric_pair = None
                if not a.identifier and not b.identifier and (a.parse_text or b.parse_text):
                    if a.parse_text and b.parse_text and x.dtype.kind == "O" and y.dtype.kind == "O":
                        # Per-record numeric comparison of text measurements;
                        # textual pairs keep lexical comparison. Never infer a
                        # column's semantics from the contents of one block.
                        nx = pd.to_numeric(pd.Series(x), errors="coerce").to_numpy(float, na_value=np.nan)
                        ny = pd.to_numeric(pd.Series(y), errors="coerce").to_numpy(float, na_value=np.nan)
                        numeric_pair = ~np.isnan(nx) & ~np.isnan(ny)
                    else:
                        x = self.numeric(Value(x, identifier=a.identifier, parse_text=a.parse_text))
                        y = self.numeric(Value(y, identifier=b.identifier, parse_text=b.parse_text))
                mask = valid(x) & valid(y)
                out = np.zeros(self.n, dtype=bool)
                funcs = {"=": np.equal, "==": np.equal, "!=": np.not_equal, "<": np.less, ">": np.greater,
                         "<=": np.less_equal, ">=": np.greater_equal}
                textual = mask if numeric_pair is None else mask & ~numeric_pair
                out[textual] = funcs[op](x[textual], y[textual])
                if numeric_pair is not None:
                    numeric = mask & numeric_pair & np.isfinite(nx) & np.isfinite(ny)
                    out[numeric] = funcs[op](nx[numeric], ny[numeric])
                result = Value(out)
            else:
                x, y = self.numeric(a), self.numeric(b)
                unit = None
                if op in ("+", "-"):
                    (x, y), unit = self.compatible([a, b])
                    x, y = self.numeric(Value(x, identifier=a.identifier, parse_text=a.parse_text)), self.numeric(Value(y, identifier=b.identifier, parse_text=b.parse_text))
                elif op in ("*", "/"):
                    unit = ((a.unit or u.dimensionless_unscaled)*(b.unit or u.dimensionless_unscaled) if op == "*"
                            else (a.unit or u.dimensionless_unscaled)/(b.unit or u.dimensionless_unscaled))
                    if a.unit is None and b.unit is None:
                        unit = None
                elif op in ("^", "e"):
                    if b.unit is not None and b.unit != u.dimensionless_unscaled:
                        raise CombinationError("Power must be dimensionless.")
                    if a.unit is not None:
                        if not b.literal:
                            raise CombinationError("A unitful power requires a constant exponent.")
                        exponent = node[3]
                        if exponent[0] == "number":
                            power = exponent[1]
                        elif exponent[0] == "unary" and exponent[1] in ("+", "-") and exponent[2][0] == "number":
                            power = exponent[2][1]*(-1 if exponent[1] == "-" else 1)
                        else:
                            raise CombinationError("A unitful power requires a numeric literal exponent.")
                        unit = a.unit**power
                elif a.unit is not None or b.unit is not None:
                    raise CombinationError("Logarithms require dimensionless input.")
                with np.errstate(all="ignore"):
                    funcs = {"+": np.add, "-": np.subtract, "*": np.multiply, "/": np.divide,
                             "^": np.power, "e": np.power, "l": lambda p, q: np.log(p)/np.log(q)}
                    out = funcs[op](x, y).astype(float)
                out[~np.isfinite(out)] = np.nan
                result = Value(out, unit, a.literal and b.literal)
        elif kind == "function":
            result = self.function(node)
        else:
            raise CombinationError(f"Unsupported expression node {kind}.")
        self.cache[node] = result
        return result

    def function(self, node):
        name = node[1]
        if name in REDUCTIONS:
            items = ExpressionPlan.flatten(node[2])
            values = [self.run(n) for n in items]
            data, unit = self.compatible(values)
            factors = self.factors(values)
            matrix = np.column_stack([self.numeric(Value(d, identifier=v.identifier, parse_text=v.parse_text)) for d, v in zip(data, values)])
            present = np.isfinite(matrix)
            enough = present.sum(axis=1) >= self.options.get("min_count", 1)
            if name == "COUNT":
                return Value(present.sum(axis=1))
            if name in ("MEDIAN", "MIN", "MAX", "SUM", "QSUM", "NMAD"):
                weights = np.zeros_like(matrix)
                rows = np.flatnonzero(present.any(axis=1))
                with np.errstate(all="ignore"):
                    if name == "MEDIAN":
                        # pandas handles empty rows without warning.
                        out = pd.DataFrame(matrix).median(axis=1).to_numpy()
                        order = np.argsort(np.where(present, matrix, np.inf), axis=1, kind="stable")
                        count = present.sum(axis=1)
                        for r in rows:
                            k = count[r]
                            middle = [(k-1)//2] if k % 2 else [k//2-1, k//2]
                            weights[r, order[r, middle]] = 1/len(middle)
                    elif name in ("MIN", "MAX"):
                        out = np.full(self.n, np.nan)
                        pick = (np.nanargmin if name == "MIN" else np.nanargmax)(matrix[rows], axis=1)
                        out[rows] = matrix[rows, pick]
                        weights[rows, pick] = 1.
                    elif name == "SUM":
                        out = np.where(present.any(axis=1), np.nansum(matrix, axis=1), np.nan)
                        weights = present.astype(float)
                    elif name == "QSUM":
                        out = np.where(present.any(axis=1), np.sqrt(np.nansum(matrix**2, axis=1)), np.nan)
                        weights = np.where(present, matrix/out[:, None], 0.)
                    else:
                        center = np.nanmedian(np.where(present, matrix, np.nan)[rows], axis=1)
                        out = np.full(self.n, np.nan)
                        out[rows] = 1.4826*np.nanmedian(np.abs(matrix[rows]-center[:, None]), axis=1)
                out = np.where(enough, out, np.nan)
                self.cache[("weights", node)] = (np.where(enough[:, None], weights, 0.), factors)
                return Value(out, unit)
            errors = None
            if node[3] is not None:
                ev = [self.run(n) for n in ExpressionPlan.flatten(node[3])]
                converted = []
                for value in ev:
                    data = self.numeric(value)
                    if unit is not None:
                        if value.unit is None:
                            raise CombinationError("Uncertainty units must be declared when measurement units are declared.")
                        try:
                            data = data*value.unit.to(unit)
                        except u.UnitConversionError as exc:
                            raise CombinationError("Uncertainty and measurement units are incompatible.") from exc
                    elif value.unit is not None:
                        raise CombinationError("Measurement unit is unknown but uncertainty unit is declared.")
                    converted.append(data)
                errors = np.column_stack(converted)
            elif name in WEIGHTED:
                errors = self._element_errors(node, items, unit)
                if errors is not None:
                    errors = errors*np.array(factors)[None, :]
            options = {"sigma": None, "min_count": 1, **self.options}
            # Averaging in flux ("space": "flux") is an explicit column option, never an inferred conversion.
            fit = combine_photometry(matrix, errors=errors, **options)
            label = f"stat{len(self.diagnostics)+1}"
            self.diagnostics[label] = {"function": name, "table": fit.table, "weighted": errors is not None,
                                       "used_mask": fit.used_mask, "node": node, "unit": unit}
            used = fit.used_mask & fit.table.valid.to_numpy()[:, None]
            with np.errstate(all="ignore"):
                if options.get("space") == "flux":
                    flux = 10**(-.4*matrix)
                    w = np.where(used, (1/(flux*errors**2) if errors is not None else flux), 0.)
                else:
                    w = np.where(used, (1/errors**2 if errors is not None else 1.), 0.)
                w = np.nan_to_num(w/w.sum(axis=1, keepdims=True), nan=0.)
            self.cache[("weights", node)] = (w, factors)
            if name == "CHI2R":
                return Value(fit.table["chi2_reduced"].to_numpy())
            return Value(fit.table[STATISTICS[name]].to_numpy(), unit)
        value = self.run(node[2])
        data, unit = self.numeric(value), value.unit
        if name in ("LOG", "LOG2", "LOG10", "EXP"):
            if unit is not None and unit != u.dimensionless_unscaled:
                raise CombinationError(f"{name} requires dimensionless values.")
            unit = None
        if name == "SQRT" and unit is not None:
            unit = unit**.5
        with np.errstate(all="ignore"):
            out = {"LOG": np.log, "LOG2": np.log2, "LOG10": np.log10, "EXP": np.exp,
                   "SQRT": np.sqrt, "ABS": np.abs, "C_SIGN": np.negative}[name](data).astype(float)
        out[~np.isfinite(out)] = np.nan
        return Value(out, unit)
