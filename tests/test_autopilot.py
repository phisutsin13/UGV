import pytest

from ugv.autopilot import AutoParams, AutoState, Phase, decide
from ugv.sensors import SensorReading

P = AutoParams()


def rd(d, now=100.0, pir=False):
    return SensorReading(d, pir, now)


def run(state, d, now, pir=False, at=None):
    return decide(state, rd(d, now if at is None else at, pir), now, P)


def test_clear_path_cruises():
    l, r, st, why = run(AutoState(), 200, 100.0)
    assert (l, r) == (0.25, 0.25) and st.phase == Phase.CRUISE and why


def test_slows_near_obstacle():
    l, r, st, _ = run(AutoState(), 40, 100.0)
    assert P.slow < l < P.cruise and l == r and st.phase == Phase.SLOW


def test_slow_speed_decreases_linearly_with_distance():
    a = run(AutoState(), 55, 100.0)[0]
    b = run(AutoState(), 30, 100.0)[0]
    assert a > b >= P.slow


def test_close_obstacle_backs_up():
    l, r, st, _ = run(AutoState(), 20, 100.0)
    assert l < 0 and r < 0 and st.phase == Phase.BACKUP


def test_backup_then_turn():
    _, _, st, _ = run(AutoState(), 20, 100.0)
    # ยังอยู่ในช่วงถอย แม้ระยะเปลี่ยนเป็นโล่งแล้ว
    l, r, st, _ = run(st, 200, 100.3)
    assert l < 0 and st.phase == Phase.BACKUP
    l, r, st, _ = run(st, 200, 100.0 + P.backup_s + 0.05)
    assert l == -r and l != 0 and st.phase == Phase.TURN


def test_turn_finishes_then_cruises():
    _, _, st, _ = run(AutoState(), 20, 100.0)
    _, _, st, _ = run(st, 200, 100.7)  # เข้า TURN
    l, r, st, _ = run(st, 200, 100.7 + P.turn_s * 4)
    assert (l, r) == (0.25, 0.25) and st.phase == Phase.CRUISE


def test_unknown_distance_stops_not_cruises():
    l, r, st, _ = run(AutoState(), None, 100.0)
    assert l < 0 and r < 0 and st.phase == Phase.BACKUP


def test_stale_sensor_stops():
    l, r, st, why = run(AutoState(), 200, 100.0, at=98.0)
    assert (l, r) == (0, 0) and st.phase == Phase.HALT and "เซ็นเซอร์" in why


def test_no_reading_halts():
    l, r, st, _ = decide(AutoState(), None, 100.0, P)
    assert (l, r) == (0, 0) and st.phase == Phase.HALT


def test_stale_halt_interrupts_backup_and_recovers():
    _, _, st, _ = run(AutoState(), 20, 100.0)
    l, r, st, _ = run(st, 200, 100.2, at=90.0)
    assert (l, r) == (0, 0) and st.phase == Phase.HALT
    l, r, st, _ = run(st, 200, 105.0)
    assert (l, r) == (0.25, 0.25) and st.phase == Phase.CRUISE


def _turn_duration(st, t0):
    """คืนระยะเวลา TURN ที่ตั้งไว้หลังจบ BACKUP"""
    _, _, st2, _ = run(st, 200, t0 + P.backup_s + 0.05)
    assert st2.phase == Phase.TURN
    return st2.until - (t0 + P.backup_s + 0.05)


def test_repeated_obstacles_turn_longer():
    st = AutoState()
    _, _, st, _ = run(st, 20, 100.0)
    first = _turn_duration(st, 100.0)
    st = AutoState()
    for t in (100.0, 102.0, 104.0):
        # เจอสิ่งกีดขวางซ้ำ: จบการหมุนเก่า แล้วเจออีก
        _, _, st, _ = run(AutoState(recent_obstacles=st.recent_obstacles, turn_dir=st.turn_dir), 20, t)
    third = _turn_duration(st, 104.0)
    assert third > first


def test_repeat_within_3s_flips_turn_direction():
    _, _, st, _ = run(AutoState(), 20, 100.0)
    d1 = st.turn_dir
    _, _, st, _ = run(AutoState(recent_obstacles=st.recent_obstacles, turn_dir=st.turn_dir), 20, 101.0)
    assert st.turn_dir == -d1


def test_obstacle_history_is_pruned():
    _, _, st, _ = run(AutoState(recent_obstacles=[1.0, 2.0]), 20, 100.0)
    assert st.recent_obstacles == [100.0]


def test_turn_duration_capped_at_3x():
    st = AutoState(recent_obstacles=[95, 96, 97, 98, 99])
    _, _, st, _ = run(st, 20, 100.0)
    assert _turn_duration(st, 100.0) == pytest.approx(P.turn_s * 3)


def test_pir_does_not_change_drive():
    a = run(AutoState(), 40, 100.0, pir=True)[:2]
    b = run(AutoState(), 40, 100.0, pir=False)[:2]
    assert a == b
