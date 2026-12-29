"""
Calculates the range of bitwise operations from the ranges of their inputs.

The limits are exact: there are values within the input ranges for which the result is the minimum and the maximum. The functions for
non-negative numbers are from Henry S. Warren: Hacker's Delight, chapter 4-3 (Propagating Bounds through Logical Operations). They go
through the bits from the top, and change one of the inputs where that makes the result smaller or larger.
"""
from typing import Tuple

Range = Tuple[int, int] # Minimum and maximum, both included

def _top_bit(value: int) -> int:
    return 1 << (value.bit_length() - 1)

def _min_or(a: Range, b: Range) -> int:
    (min_a, max_a), (min_b, max_b) = a, b
    # Where only one of them has a 1, the other one can have it as well: its lower bits can be 0 then
    bits = min_a ^ min_b
    while bits != 0:
        bit = _top_bit(bits)
        if min_b & bit:
            candidate = (min_a | bit) & -bit
            if candidate <= max_a:
                return candidate | min_b
        else:
            candidate = (min_b | bit) & -bit
            if candidate <= max_b:
                return min_a | candidate
        bits ^= bit
    return min_a | min_b

def _max_or(a: Range, b: Range) -> int:
    (min_a, max_a), (min_b, max_b) = a, b
    # Where both have a 1, one of them can do without: its lower bits can be 1 then
    bits = max_a & max_b
    while bits != 0:
        bit = _top_bit(bits)
        candidate = (max_a - bit) | (bit - 1)
        if candidate >= min_a:
            return candidate | max_b
        candidate = (max_b - bit) | (bit - 1)
        if candidate >= min_b:
            return max_a | candidate
        bits ^= bit
    return max_a | max_b

def _min_xor(a: Range, b: Range) -> int:
    (min_a, max_a), (min_b, max_b) = a, b
    bits = min_a ^ min_b
    while bits != 0:
        bit = _top_bit(bits)
        if min_b & bit:
            candidate = (min_a | bit) & -bit
            if candidate <= max_a:
                min_a = candidate
        else:
            candidate = (min_b | bit) & -bit
            if candidate <= max_b:
                min_b = candidate
        bits = (min_a ^ min_b) & (bit - 1)
    return min_a ^ min_b

def _max_xor(a: Range, b: Range) -> int:
    (min_a, max_a), (min_b, max_b) = a, b
    bits = max_a & max_b
    while bits != 0:
        bit = _top_bit(bits)
        candidate = (max_a - bit) | (bit - 1)
        if candidate >= min_a:
            max_a = candidate
        else:
            candidate = (max_b - bit) | (bit - 1)
            if candidate >= min_b:
                max_b = candidate
        bits = max_a & max_b & (bit - 1)
    return max_a ^ max_b

def get_bitwise_range(operation: str, a: Range, b: Range) -> Range:
    """
    Returns the range of 'a & b', 'a | b' or 'a ^ b' ('operation' is "AND", "OR" or "XOR")
    """
    # Work on two's complement numbers with a common sign bit. The sign must not change within a range, so split them at 0.
    sign_bit = 1 << max(limit.bit_length() for limit in a + b)
    mask = 2 * sign_bit - 1
    def split(limits: Range) -> Tuple[Range, ...]:
        parts = ((limits[0], min(limits[1], -1)), (max(limits[0], 0), limits[1]))
        return tuple((first & mask, last & mask) for first, last in parts if first <= last)
    def invert(limits: Range) -> Range:
        return limits[1] ^ mask, limits[0] ^ mask

    results = []
    for part_a in split(a):
        for part_b in split(b):
            if operation == "OR":
                results += (_min_or(part_a, part_b), _max_or(part_a, part_b))
            elif operation == "AND":
                # a & b is ~(~a | ~b)
                inverted = invert(part_a), invert(part_b)
                results += (_max_or(*inverted) ^ mask, _min_or(*inverted) ^ mask)
            else:
                assert operation == "XOR"
                results += (_min_xor(part_a, part_b), _max_xor(part_a, part_b))
    results = tuple(result - 2 * sign_bit if result & sign_bit else result for result in results)
    return min(results), max(results)
