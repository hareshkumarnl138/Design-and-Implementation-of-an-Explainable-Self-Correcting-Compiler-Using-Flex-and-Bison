"""Conservative, target-profile-aware C scalar constant evaluation for TAC."""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field


FLOAT_BODY = r"(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)"
INTEGER_BODY = r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|0[0-7]*|[1-9]\d*)"
FLOAT_TOKEN = re.compile(rf"^[+-]?{FLOAT_BODY}[fFlL]?$")
INTEGER_TOKEN = re.compile(
    rf"^([+-]?{INTEGER_BODY})((?:[uU](?:[lL]{{1,2}})?|[lL]{{1,2}}[uU]?)?)$"
)
OPERAND = rf"(?:[A-Za-z_]\w*|[+-]?(?:{FLOAT_BODY}[fFlL]?|{INTEGER_BODY}(?:[uU](?:[lL]{{1,2}})?|[lL]{{1,2}}[uU]?)?))"
BINARY = re.compile(
    rf"^({OPERAND})\s*(==|!=|<=|>=|<<|>>|&&|\|\||[+*/%&|^<>-])\s*({OPERAND})$"
)
UNARY = re.compile(rf"^(!|~|\+|-)\s*([A-Za-z_]\w*|(?:{FLOAT_BODY}|{INTEGER_BODY})(?:[fFuUlL]*))$")

DECLARATION = re.compile(r"^#\s*declare\s+(.+?)\s+([A-Za-z_]\w*)\s*$")


@dataclass(frozen=True)
class CType:
    name: str
    category: str                 # "integer", "float", or "unsupported"
    bits: int = 0
    signed: bool = True
    rank: int = 0
    floating_rank: int = 0


@dataclass(frozen=True)
class TypedConstant:
    value: int | float
    ctype: CType


@dataclass
class TypeEnvironment:
    abi: str = "lp64"
    globals: dict[str, CType] = field(default_factory=dict)
    locals: dict[str, dict[str, CType]] = field(default_factory=dict)
    return_types: dict[str, CType] = field(default_factory=dict)

    @classmethod
    def from_lines(cls, lines: list[str], abi: str = "lp64") -> "TypeEnvironment":
        env = cls(abi=abi)
        active_function: str | None = None
        for raw in lines:
            line = raw.strip()
            if line.startswith("function "):
                active_function = line[len("function "):].rstrip(":").strip()
                env.locals.setdefault(active_function, {})
                continue
            if line.startswith("end function"):
                active_function = None
                continue
            if active_function is not None and line.startswith("# return-type "):
                return_type = parse_type_name(line[len("# return-type "):], abi)
                if return_type.category != "unsupported":
                    env.return_types[active_function] = return_type
                continue
            parameter = re.match(r"^#\s*parameter\s+(.+?)\s+([A-Za-z_]\w*)$", line)
            if active_function is not None and parameter:
                parameter_type = parse_type_name(parameter.group(1), abi)
                if parameter_type.category != "unsupported":
                    env.locals.setdefault(active_function, {})[parameter.group(2)] = parameter_type
                continue
            declaration = DECLARATION.match(line)
            if not declaration:
                continue
            ctype = parse_type_name(declaration.group(1), abi)
            if ctype.category == "unsupported":
                continue
            name = declaration.group(2)
            if active_function is None:
                env.globals[name] = ctype
            else:
                env.locals.setdefault(active_function, {})[name] = ctype
        return env

    def get(self, function_name: str, name: str | None) -> CType | None:
        if not name:
            return None
        local = self.locals.get(function_name, {})
        if name in local:
            return local[name]
        return self.globals.get(name)


def _integer_type(rank: int, signed: bool, abi: str) -> CType:
    if rank == 1:
        name, bits = ("signed char" if signed else "unsigned char"), 8
    elif rank == 2:
        name, bits = ("short" if signed else "unsigned short"), 16
    elif rank == 3:
        name, bits = ("int" if signed else "unsigned int"), 32
    elif rank == 4:
        bits = 64 if abi == "lp64" else 32
        name = "long" if signed else "unsigned long"
    else:
        name, bits = ("long long" if signed else "unsigned long long"), 64
    return CType(name, "integer", bits, signed, rank)


def parse_type_name(type_name: str, abi: str = "lp64") -> CType:
    raw = type_name.strip().lower()
    tokens = [token for token in re.split(r"\s+", raw) if token]
    if any(token in {"*", "[", "]"} for token in tokens) or "*" in raw:
        return CType(raw, "unsupported")
    tokens = [t for t in tokens if t not in {"const", "volatile", "restrict", "register", "auto"}]
    unsigned = "unsigned" in tokens
    signed = not unsigned
    if "long" in tokens and "double" in tokens:
        return CType("long double", "unsupported")
    if "double" in tokens:
        return CType("double", "float", 64, True, 0, 2)
    if "float" in tokens:
        return CType("float", "float", 32, True, 0, 1)
    if "_bool" in tokens or "bool" in tokens:
        return CType("_Bool", "integer", 8, False, 0)
    if "char" in tokens:
        return _integer_type(1, signed, abi)
    if "short" in tokens:
        return _integer_type(2, signed, abi)
    if "long" in tokens:
        return _integer_type(5 if tokens.count("long") > 1 else 4, signed, abi)
    if "int" in tokens or "signed" in tokens or "unsigned" in tokens:
        return _integer_type(3, signed, abi)
    return CType(raw, "unsupported")


def _integer_limits(ctype: CType) -> tuple[int, int]:
    if ctype.signed:
        return -(1 << (ctype.bits - 1)), (1 << (ctype.bits - 1)) - 1
    return 0, (1 << ctype.bits) - 1


def _fits(value: int, ctype: CType) -> bool:
    low, high = _integer_limits(ctype)
    return low <= value <= high


def _parse_integer_literal(token: str, abi: str) -> TypedConstant | None:
    match = INTEGER_TOKEN.fullmatch(token)
    if not match:
        return None
    signed_token, suffix = match.groups()
    sign = -1 if signed_token.startswith("-") else 1
    digits = signed_token.lstrip("+-")
    if digits.lower().startswith("0x"):
        base, decimal = 16, False
        number_text = digits[2:]
    elif digits.lower().startswith("0b"):
        base, decimal = 2, False
        number_text = digits[2:]
    elif len(digits) > 1 and digits.startswith("0"):
        base, decimal = 8, False
        number_text = digits[1:] or "0"
    else:
        base, decimal = 10, True
        number_text = digits
    try:
        magnitude = int(number_text, base)
    except ValueError:
        return None

    # Unary minus is represented in the TAC operand token. Parse the positive
    # literal first, then apply the sign using the literal's C integer type.
    suffix = suffix.lower()
    has_unsigned = "u" in suffix
    long_count = suffix.count("l")
    signed_candidates: list[CType] = []
    unsigned_candidates: list[CType] = []
    if long_count == 0:
        signed_candidates = [_integer_type(3, True, abi),
                             _integer_type(4, True, abi),
                             _integer_type(5, True, abi)]
        unsigned_candidates = [_integer_type(3, False, abi),
                               _integer_type(4, False, abi),
                               _integer_type(5, False, abi)]
        if has_unsigned:
            candidates = unsigned_candidates
        elif decimal:
            candidates = signed_candidates
        else:
            candidates = [signed_candidates[0], unsigned_candidates[0],
                          signed_candidates[1], unsigned_candidates[1],
                          signed_candidates[2], unsigned_candidates[2]]
    elif long_count == 1:
        signed_candidates = [_integer_type(4, True, abi), _integer_type(5, True, abi)]
        unsigned_candidates = [_integer_type(4, False, abi), _integer_type(5, False, abi)]
        if has_unsigned:
            candidates = unsigned_candidates
        elif decimal:
            candidates = signed_candidates
        else:
            candidates = [signed_candidates[0], unsigned_candidates[0],
                          signed_candidates[1], unsigned_candidates[1]]
    else:
        signed_candidates = [_integer_type(5, True, abi)]
        unsigned_candidates = [_integer_type(5, False, abi)]
        if has_unsigned:
            candidates = unsigned_candidates
        elif decimal:
            candidates = signed_candidates
        else:
            candidates = [signed_candidates[0], unsigned_candidates[0]]

    selected = next((candidate for candidate in candidates
                     if magnitude <= _integer_limits(candidate)[1]), None)
    if selected is None:
        return None
    value = sign * magnitude
    if not selected.signed:
        value %= 1 << selected.bits
    elif not _fits(value, selected):
        return None
    return TypedConstant(value, selected)


def _round_float(value: float, ctype: CType) -> float | None:
    if not math.isfinite(value):
        return None
    try:
        if ctype.bits == 32:
            rounded = struct.unpack("!f", struct.pack("!f", value))[0]
        elif ctype.bits == 64:
            rounded = float(value)
        else:
            return None
    except (OverflowError, struct.error):
        return None
    return rounded if math.isfinite(rounded) else None


def parse_literal(token: str, abi: str = "lp64") -> TypedConstant | None:
    text = token.strip()
    integer = _parse_integer_literal(text, abi)
    if integer is not None:
        return integer
    if not FLOAT_TOKEN.fullmatch(text):
        return None
    suffix = text[-1:] if text[-1:] in "fFlL" else ""
    if suffix.lower() == "l":
        # Python's binary64 arithmetic cannot faithfully model target long double.
        return None
    core = text[:-1] if suffix else text
    try:
        value = float(core)
    except ValueError:
        return None
    ctype = CType("float", "float", 32, True, 0, 1) if suffix.lower() == "f" else \
            CType("double", "float", 64, True, 0, 2)
    rounded = _round_float(value, ctype)
    return None if rounded is None else TypedConstant(rounded, ctype)


def _promote_integer(ctype: CType) -> CType:
    int_type = _integer_type(3, True, "lp64")
    uint_type = _integer_type(3, False, "lp64")
    if ctype.rank < 3:
        if not ctype.signed and ctype.bits >= int_type.bits:
            return uint_type
        return int_type
    return ctype


def _usual_arithmetic_type(left: CType, right: CType, abi: str) -> CType | None:
    if left.category == "float" or right.category == "float":
        floats = [t for t in (left, right) if t.category == "float"]
        return max(floats, key=lambda t: t.floating_rank)
    if left.category != "integer" or right.category != "integer":
        return None
    a, b = _promote_integer(left), _promote_integer(right)
    if a.rank == b.rank:
        return _integer_type(a.rank, a.signed and b.signed, abi)
    high, low = (a, b) if a.rank > b.rank else (b, a)
    if not high.signed:
        return high
    if high.bits > low.bits:
        return high
    return _integer_type(high.rank, False, abi)


def _convert(value: TypedConstant, target: CType, abi: str) -> TypedConstant | None:
    if target.category == "unsupported":
        return None
    source_value = value.value
    if target.category == "integer":
        if target.rank == 0:  # _Bool
            return TypedConstant(1 if source_value != 0 else 0, target)
        try:
            integer = int(source_value)  # C floating-to-integer conversion truncates toward zero.
        except (ValueError, OverflowError):
            return None
        if isinstance(source_value, float) and not math.isfinite(source_value):
            return None
        if target.signed:
            if not _fits(integer, target):
                # Out-of-range conversion to signed integer is implementation-defined.
                return None
            return TypedConstant(integer, target)
        return TypedConstant(integer % (1 << target.bits), target)
    if target.category == "float":
        try:
            number = float(source_value)
        except (ValueError, OverflowError):
            return None
        rounded = _round_float(number, target)
        return None if rounded is None else TypedConstant(rounded, target)
    return None


def _resolve_operand(token: str, constants: dict[str, TypedConstant],
                     abi: str) -> TypedConstant | None:
    if token in constants:
        return constants[token]
    return parse_literal(token, abi)


def _numeric_value(value: TypedConstant) -> int | float:
    return value.value


def _eval_binary(left: TypedConstant, operator: str, right: TypedConstant,
                 abi: str) -> TypedConstant | None:
    a, b = left.value, right.value

    if operator in {"&&", "||"}:
        truth = (a != 0)
        other = (b != 0)
        result = (truth and other) if operator == "&&" else (truth or other)
        return TypedConstant(1 if result else 0, _integer_type(3, True, abi))

    common = _usual_arithmetic_type(left.ctype, right.ctype, abi)
    if common is None:
        return None
    converted_left = _convert(left, common, abi)
    converted_right = _convert(right, common, abi)
    if converted_left is None or converted_right is None:
        return None
    a, b = converted_left.value, converted_right.value

    if operator in {"==", "!=", "<", ">", "<=", ">="}:
        comparisons = {
            "==": a == b, "!=": a != b, "<": a < b,
            ">": a > b, "<=": a <= b, ">=": a >= b,
        }
        return TypedConstant(1 if comparisons[operator] else 0,
                            _integer_type(3, True, abi))

    if operator in {"&", "|", "^"}:
        if common.category != "integer":
            return None
        mask = (1 << common.bits) - 1
        ua, ub = int(a) & mask, int(b) & mask
        result = {"&": ua & ub, "|": ua | ub, "^": ua ^ ub}[operator]
        if common.signed and result & (1 << (common.bits - 1)):
            result -= 1 << common.bits
        return TypedConstant(result, common)

    if operator in {"<<", ">>"}:
        left_promoted = _promote_integer(left.ctype)
        right_promoted = _promote_integer(right.ctype)
        if left_promoted.category != "integer" or right_promoted.category != "integer":
            return None
        lhs = _convert(left, left_promoted, abi)
        rhs = _convert(right, right_promoted, abi)
        if lhs is None or rhs is None:
            return None
        count = int(rhs.value)
        if count < 0 or count >= left_promoted.bits:
            return None
        value_int = int(lhs.value)
        if operator == "<<":
            if left_promoted.signed:
                if value_int < 0:
                    return None
                shifted = value_int << count
                if not _fits(shifted, left_promoted):
                    return None  # signed left-shift overflow is undefined
                return TypedConstant(shifted, left_promoted)
            return TypedConstant((value_int << count) % (1 << left_promoted.bits),
                                 left_promoted)
        if left_promoted.signed and value_int < 0:
            return None  # right-shifting a negative signed value is implementation-defined
        return TypedConstant(value_int >> count, left_promoted)

    if common.category == "float":
        if operator not in {"+", "-", "*", "/"}:
            return None
        if operator == "/" and b == 0:
            return None
        if operator == "+":
            result = float(a) + float(b)
        elif operator == "-":
            result = float(a) - float(b)
        elif operator == "*":
            result = float(a) * float(b)
        else:
            result = float(a) / float(b)
        rounded = _round_float(result, common)
        return None if rounded is None else TypedConstant(rounded, common)

    if operator == "%":
        if int(b) == 0:
            return None
        quotient = abs(int(a)) // abs(int(b))
        quotient = -quotient if (int(a) < 0) != (int(b) < 0) else quotient
        result = int(a) - quotient * int(b)
    elif operator == "/":
        if int(b) == 0:
            return None
        low, _ = _integer_limits(common)
        if common.signed and int(a) == low and int(b) == -1:
            return None
        quotient = abs(int(a)) // abs(int(b))
        result = -quotient if (int(a) < 0) != (int(b) < 0) else quotient
    elif operator == "+":
        result = int(a) + int(b)
    elif operator == "-":
        result = int(a) - int(b)
    elif operator == "*":
        result = int(a) * int(b)
    else:
        return None

    if common.signed:
        return TypedConstant(result, common) if _fits(result, common) else None
    return TypedConstant(result % (1 << common.bits), common)


def evaluate_expression(expression: str, constants: dict[str, TypedConstant],
                        env: TypeEnvironment, function_name: str,
                        target_name: str | None = None,
                        target_ctype: CType | None = None) -> TypedConstant | None:
    """Evaluate only simple TAC scalar expressions where C semantics are known."""
    text = expression.strip()
    target_type = target_ctype or env.get(function_name, target_name)

    binary = BINARY.fullmatch(text)
    if binary:
        left_token, operator, right_token = binary.groups()
        left = _resolve_operand(left_token, constants, env.abi)
        right = _resolve_operand(right_token, constants, env.abi)
        if left is None or right is None:
            return None
        result = _eval_binary(left, operator, right, env.abi)
        return _convert(result, target_type, env.abi) if result and target_type else result

    unary = UNARY.fullmatch(text)
    if unary:
        operator, operand_token = unary.groups()
        operand = _resolve_operand(operand_token, constants, env.abi)
        if operand is None:
            return None
        ctype = _promote_integer(operand.ctype) if operand.ctype.category == "integer" else operand.ctype
        converted = _convert(operand, ctype, env.abi)
        if converted is None:
            return None
        value = converted.value
        if operator == "!":
            result = TypedConstant(1 if value == 0 else 0, _integer_type(3, True, env.abi))
        elif operator == "+":
            result = converted
        elif operator == "-":
            if ctype.category == "integer":
                if ctype.signed and int(value) == _integer_limits(ctype)[0]:
                    return None
                negated = -int(value)
                if ctype.signed:
                    if not _fits(negated, ctype):
                        return None
                else:
                    negated %= 1 << ctype.bits
                result = TypedConstant(negated, ctype)
            else:
                rounded = _round_float(-float(value), ctype)
                if rounded is None:
                    return None
                result = TypedConstant(rounded, ctype)
        elif operator == "~" and ctype.category == "integer":
            mask = (1 << ctype.bits) - 1
            inverted = (~int(value)) & mask
            if ctype.signed and inverted & (1 << (ctype.bits - 1)):
                inverted -= 1 << ctype.bits
            result = TypedConstant(inverted, ctype)
        else:
            return None
        return _convert(result, target_type, env.abi) if target_type else result

    value = _resolve_operand(text, constants, env.abi)
    if value is None:
        return None
    return _convert(value, target_type, env.abi) if target_type else value


def format_constant(value: TypedConstant) -> str | None:
    """Render a literal without changing its C type on a later optimizer pass."""
    if isinstance(value.value, int):
        ctype = value.ctype
        if ctype.category != "integer":
            return None
        # The decimal token 2147483648 is long/long long, not int. There is
        # no suffix that spells an int constant at INT_MIN, so keep the name.
        if ctype.signed and ctype.rank == 3 and value.value == -(1 << (ctype.bits - 1)):
            return None
        rendered = str(value.value)
        if ctype.rank == 4:
            rendered += "L" if ctype.signed else "UL"
        elif ctype.rank == 5:
            rendered += "LL" if ctype.signed else "ULL"
        elif ctype.rank == 3 and not ctype.signed:
            rendered += "U"
        return rendered

    if value.ctype.category != "float":
        return None
    rendered = format(value.value, ".17g" if value.ctype.bits == 64 else ".9g")
    if "." not in rendered and "e" not in rendered.lower():
        rendered += ".0"
    if value.ctype.bits == 32:
        rendered += "f"
    return rendered
