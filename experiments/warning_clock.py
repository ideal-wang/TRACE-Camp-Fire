"""V5 government issue-time shift with fixed recipient delays and jitter keys."""
from __future__ import annotations
import json, runpy, sys
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
POP = ROOT / 'simulation/engine/population'
sys.path.insert(0, str(POP))
import perception_model as pm

if not __debug__:
    raise RuntimeError('Enable input checks. Do not use python -O.')
assert Path(pm.__file__).resolve() == POP / 'perception_model.py'
DESIGN = json.loads((ROOT / 'data/notification/design.json').read_text('utf-8'))
SHIFTS = DESIGN['shifts_min']
ORIGINAL = pm.BROADCAST_TIMELINE
TARGET = frozenset(DESIGN['warnings'] + DESIGN['orders'])
assert SHIFTS == {'early': -30, 'base': 0, 'late': 30}
assert DESIGN['delay_offsets_min'] == {'general': 0, 'order': 0}
assert len({e.time for e in ORIGINAL}) == len(ORIGINAL) == 18
assert [e.time for e in ORIGINAL if e.target_type == 'general'] == DESIGN['fixed_info']
assert [e.time for e in ORIGINAL if e.target_areas in [('concow',), ('pulga',)]] == DESIGN['fixed_outside']
assert len(TARGET) == 10 and len(DESIGN['warnings']) == 3 and len(DESIGN['orders']) == 7
assert [e.time for e in ORIGINAL if e.level=='warning' and e.time in TARGET] == DESIGN['warnings']
assert [e.time for e in ORIGINAL if e.level=='order' and e.time in TARGET] == DESIGN['orders']
assert TARGET == {e.time for e in ORIGINAL if e.level in ('order','warning') and
                  (e.target_community == 'Paradise' or any('paradise' in a for a in e.target_areas))}

def schedule(arm):
    """Return pairs in baseline ID order, including unaltered background events."""
    delta = timedelta(minutes=SHIFTS[arm])
    result = []
    for source in ORIGINAL:
        event = source
        if source.time in TARGET and delta:
            t = pm.parse_sim_time(source.time) + delta
            assert t.date() == pm.parse_sim_time(source.time).date()
            event = replace(source, time=t.strftime('%H:%M'))
        result.append((source, event))
    return result

@contextmanager
def shifted(arm):
    # Separate scenario processes prevent cache leakage. At +30 min the 07:32
    # warning and 08:02 general post collide. Never key events by shifted time.
    assert pm.BROADCAST_TIMELINE is ORIGINAL
    pairs = schedule(arm)
    originals = {id(m): old for old, m in pairs if old is not m}
    original_visible = pm.event_visible_to_household
    delta = timedelta(minutes=SHIFTS[arm])

    def visible(event, current_time, household, semantic_area):
        source = originals.get(id(event))
        if source is None:
            return original_visible(event, current_time, household, semantic_area)
        # Compare t - shift with the original message. The engine uses the
        # unshifted event key for jitter, while the formatted message and
        # its place among the last five use its actual scenario timestamp.
        now = pm.parse_sim_time(current_time)
        params = household.get('behavior_params') or {}
        floor = params.get('official_information_receptive_time_min_from_0600')
        if floor not in (None, ''):
            if now < pm.parse_sim_time('06:00') + timedelta(minutes=max(0., float(floor))):
                return False
            household = dict(household, behavior_params=dict(params,
                             official_information_receptive_time_min_from_0600=None))
        return original_visible(source, now - delta, household, semantic_area)

    try:
        if delta:
            pm.BROADCAST_TIMELINE = tuple(sorted((m for _,m in pairs), key=lambda m:m.time))
            pm.event_visible_to_household = visible
        yield pairs
    finally:
        pm.BROADCAST_TIMELINE = ORIGINAL
        pm.event_visible_to_household = original_visible

def verify():
    import csv
    with (ROOT/'data/notification/events.csv').open(encoding='utf-8-sig', newline='') as f:
        reference = list(csv.DictReader(f))
    if len(reference) != 10:
        raise ValueError('Expected ten notices')
    for arm in ('early','base','late'):
        with shifted(arm) as pairs:
            times = {old.time: new.time for old, new in pairs}
            if len(times) != 18 or any(times[r['baseline']] != r['baseline' if arm=='base' else arm] for r in reference):
                raise ValueError(f'Notice timing mismatch for {arm}')
            if any(t != times[t] for t in set(times)-TARGET):
                raise ValueError('A background event moved')
            if arm == 'late' and sum(m.time=='08:02' for m in pm.BROADCAST_TIMELINE) != 2:
                raise ValueError('Overlapping events lost')
    print('Verified ten shifted notices and eight unchanged events for each scenario.')


if __name__ == '__main__':
    if len(sys.argv)==1:
        verify()
    else:
        arm = {'-30':'early','30':'late'}[sys.argv[1]]
        script = Path(sys.argv[2]).resolve()
        if script != POP/'rule_based_evacuation_engine.py':
            raise ValueError('Expected the v5 behavior stage')
        sys.argv = sys.argv[2:]
        with shifted(arm):
            runpy.run_path(str(script), run_name='__main__')
