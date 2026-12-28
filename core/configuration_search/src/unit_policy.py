"""Area table and static assignment helpers adapted from c65cfbb."""
from copy import deepcopy
import math


def read_costs(document, units):
    """Require a complete, positive unit-area table with explicit provenance."""
    if document.get('schema') != 1 or not document.get('source'):
        raise ValueError('Expected an area cost table with schema 1 and source')
    costs = document['unit_area_um2']
    required = units | {'exact32', 'exact64'}
    if set(costs) != required or any(
        type(value) not in (int, float) or not math.isfinite(value) or not 0 < value < 1e9
        for value in costs.values()
    ):
        raise ValueError('Invalid or incomplete unit-area costs')
    return costs


def with_units(profile, replacements, units):
    """Copy the profile with static near-approximate replacements applied."""
    result = deepcopy(profile)
    by_group = {item['node']: item for item in result['baseline']}
    seen = set()
    for replacement in replacements:
        group, unit = replacement['node'], replacement['unit']
        if group in seen or group not in by_group or by_group[group]['unit'] == 'exact':
            raise ValueError('Invalid approximate replacement group')
        if unit not in units:
            raise ValueError('Invalid approximate replacement unit')
        seen.add(group)
        by_group[group]['unit'] = unit
    return result


def select(profile, bounds, areas, max_wce=None):
    """Minimize standalone area per approximate group, keeping exact groups fixed."""
    if max_wce is not None and (type(max_wce) is not int or max_wce < 0):
        raise ValueError("Expected a nonnegative integer WCE limit")
    units = set(bounds)
    costs = read_costs(areas, units)
    if not units or any(type(b.get("wce")) is not int or b["wce"] < 0 for b in bounds.values()):
        raise ValueError("Invalid unit error bounds")
    seen = set()
    replacements = []
    for item in profile["baseline"]:
        group, current = item["node"], item["unit"]
        if type(group) is not int or group < 0 or group in seen:
            raise ValueError(f"Invalid or duplicate group {group}")
        seen.add(group)
        if current == "exact":
            continue
        if current not in units:
            raise ValueError(f"Unknown unit {current}")
        limit = bounds[current]["wce"]
        if max_wce is not None:
            limit = min(limit, max_wce)
        candidates = [u for u in units if bounds[u]["wce"] <= limit]
        if not candidates:
            raise ValueError(f"No approximate unit satisfies WCE <= {limit} for group {group}")
        best = min(candidates, key=lambda u: (costs[u], bounds[u]["wce"], u != current, u))
        if best != current:
            replacements.append({"node": group, "unit": best})
    return with_units(profile, replacements, units)
