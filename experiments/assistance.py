"""Read-only household linkage for Fig. 9 and Table S4.

Match requests, assignments and the specific service vehicle by household.
The official cohort covers all official assignments, while official_no_vehicle
is its intersection with all_no_vehicle. Do not equate the two by assumption.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path


START = datetime(2018, 11, 8, 6, 30)
END = datetime(2018, 11, 8, 14, 30)
TIMES = [(START + timedelta(minutes=15*i)).isoformat(sep=' ') for i in range(33)]
DELAYS = {'base': (45.0, 45), 'pickup_fast': (22.5, 30), 'pickup_slow': (67.5, 75)}
WAIT = 'WAITING_FOR_PICKUP'
NO_CAR = {'no_vehicle_phone_needs_pickup', 'disabled_no_vehicle_no_phone'}


def _hash(items):
    return hashlib.sha256(json.dumps(sorted(items), separators=(',', ':')).encode('utf-8')).hexdigest()


def _rows(path):
    with path.open('r', encoding='utf-8-sig', newline='') as handle:
        yield from csv.DictReader(handle)


def _states(path):
    """Decode the state array incrementally so workers retain only small indexes."""
    decoder = json.JSONDecoder()
    with path.open('r', encoding='utf-8-sig') as handle:
        buf, pos, first = '', 0, True
        while True:
            packet = handle.read(256 * 1024)
            buf, pos = buf[pos:] + packet, 0
            while pos < len(buf):
                if buf[pos] in ' \t\r\n,':
                    pos += 1
                    continue
                if first:
                    assert buf[pos] == '[', path
                    first = False
                    pos += 1
                    continue
                if buf[pos] == ']':
                    assert not buf[pos+1:].strip() and not handle.read().strip(), path
                    return
                try:
                    state, pos = decoder.raw_decode(buf, pos)
                except json.JSONDecodeError:
                    if not packet:
                        raise
                    break
                yield state
            if not packet:
                raise ValueError(f'Incomplete state array in {path}')


def _requests(path, states):
    """First transition into WAITING_FOR_PICKUP for every household, including car owners."""
    masks = dict.fromkeys(states, 0)
    requests = {}
    with path.open('r', encoding='utf-8-sig', newline='') as handle:
        reader = csv.reader(handle)
        head = next(reader)
        ih, istep, it, istatus = (head.index(k) for k in ('household_id', 'step', 'time', 'status_after'))
        for row in reader:
            hid, step = row[ih], int(row[istep])
            assert 0 <= step < len(TIMES) and row[it] == TIMES[step], (hid, step)
            bit = 1 << step
            assert not masks[hid] & bit, ('duplicate decision', hid, step)
            masks[hid] |= bit
            if row[istatus] == WAIT and (hid not in requests or row[it] < requests[hid]):
                requests[hid] = row[it]
    assert all(mask == (1 << len(TIMES))-1 for mask in masks.values()), path
    return requests


def outcomes(path, seed, arm):
    """Return flat counts and roster hashes. No file is created or changed."""
    if not __debug__:
        raise RuntimeError('Assistance QA requires Python assertions enabled')
    path = Path(path)
    case = (seed, arm)
    configured, effective = DELAYS[arm]
    summary = json.loads((path / 'pickup/pickup_summary.json').read_text('utf-8-sig'))
    assert summary['step_minutes'] == 15 and summary['parameters']['enable_official_pickup'], case
    assert float(summary['parameters']['official_response_delay_min']) == configured, case
    # Retain final waiting status for all households. The updated policy can
    # also send some households with a vehicle to the pickup queue.
    states, no_car, waiting = {}, set(), set()
    for h in _states(path / 'behavior/household_states_after_behavior.json'):
        hid = h['household_id']
        assert hid and hid not in states and isinstance(h['has_vehicle'], bool), (case, hid)
        states[hid] = (h['archetype_id'], int(h['household_size']))
        assert (not h['has_vehicle']) == (h['archetype_id'] in NO_CAR), (case, hid)
        if not h['has_vehicle']:
            no_car.add(hid)
        if h['status'] == WAIT:
            waiting.add(hid)
    assert len(states) == summary['households'] == 11161 and len(no_car) == 767, case
    req = _requests(path / 'behavior/household_decision_timeseries.csv', states)
    assignments, vehicles, official = {}, set(), set()
    for a in _rows(path / 'pickup/pickup_assignments.csv'):
        hid, vid = a['target_household_id'], a['helper_vehicle_id']
        assert hid not in assignments and vid and vid not in vehicles, (case, hid, vid)
        assert a['request_time'] == req[hid], (case, hid)
        assert states[hid] == (a['target_archetype_id'], int(a['target_household_size'])), (case, hid)
        assert a['assignment_type'] in ('private_helper', 'official_pickup'), (case, hid)
        if a['assignment_type'] == 'official_pickup':
            official.add(hid)
            delay = datetime.fromisoformat(a['adjusted_departure_time']) - datetime.fromisoformat(req[hid])
            assert delay == timedelta(minutes=effective) and float(a['pickup_delay_min']) == effective, (case, hid)
        assignments[hid] = a
        vehicles.add(vid)
    unassigned = [r['target_household_id'] for r in _rows(path / 'pickup/pickup_unassigned_households.csv')]
    assert len(set(unassigned)) == len(unassigned) == summary['pickup_unassigned_households'], case
    assert len(assignments) == summary['pickup_assigned_households'], case
    assert len(official) == summary['official_pickup_assigned_households'], case
    assert len(waiting) == summary['waiting_households_in'] and not set(unassigned).intersection(assignments), case
    assert set(assignments).union(unassigned) == waiting and waiting.issubset(req), case
    trips, seen = {}, set()
    for t in _rows(path / 'road/vehicle_trip_summary.csv'):
        vid = t['vehicle_id']
        assert vid and vid not in seen, (case, vid)
        seen.add(vid)
        if vid in vehicles:
            trips[vid] = t
    assert trips.keys() == vehicles, (case, 'missing helper vehicles', vehicles-trips.keys())
    served, exited, refuge = set(), set(), set()
    for hid, a in assignments.items():
        v = trips[a['helper_vehicle_id']]
        assert int(v['pickup_passenger_count']) >= states[hid][1], (case, hid)
        if hid in official:
            # The official vehicle is modeled at the household at release.
            assert v['pickup_route_required'].lower() == 'false' and v['household_id'] == hid, (case, hid)
            assert v['departure_time'] == a['adjusted_departure_time'], (case, hid)
            service = None if v['status'] == 'PENDING' else datetime.fromisoformat(v['departure_time'])
        else:
            assert v['pickup_route_required'].lower() == 'true', (case, hid)
            service = datetime.fromisoformat(v['pickup_completed_time']) if v['pickup_completed_time'] else None
        if service is not None and service <= END:
            assert service >= datetime.fromisoformat(req[hid]), (case, hid, 'pickup before request')
            served.add(hid)
            if v['status'] == 'SAFE_AT_TRA':
                refuge.add(hid)
        if v['status'] == 'ESCAPED':
            assert hid in served and service <= datetime.fromisoformat(v['escape_time']) <= END, (case, hid)
            exited.add(hid)

    result = {
        'pickup_configured_delay_min': configured,
        'pickup_response_min': effective,
        'pickup_requests_hash': _hash(req.items()),
        'pickup_assignment_hash': _hash((hid, a['assignment_type'], a['helper_vehicle_id'])
                                        for hid, a in assignments.items()),
        'pickup_unassigned_hash': _hash(unassigned),
        'pickup_requesters_with_vehicle': len(req.keys() - no_car),
        'pickup_assigned_with_vehicle': len(assignments.keys() - no_car),
        'pickup_official_with_vehicle': len(official - no_car),
        'pickup_official_response_checks': len(official),
    }
    for label, group in [('official', official), ('all_no_vehicle', no_car),
                         ('official_no_vehicle', official & no_car)]:
        q, a, s = group & req.keys(), group & assignments.keys(), group & served
        x, r = group & exited, group & refuge
        assert x.isdisjoint(r) and (r | x) <= s <= a <= q <= group, (case, label)
        counts = dict(households=len(group), requesters=len(q), assigned=len(a),
                      picked_up=len(s), exited=len(x), no_recorded_request=len(group-q),
                      request_unassigned=len(q-a), assigned_not_picked_up=len(a-s),
                      picked_up_not_exited=len(s-x-r), temporary_refuge=len(r),
                      served_not_exited=len(s-x), roster_hash=_hash(group))
        result.update({f'pickup_{label}_{field}': value for field, value in counts.items()})
    return result
