"""Unit tests for HDMI-CEC scheduling and date/time helpers (cec_control.py)."""
from datetime import date, datetime
import pytest

import cec_control


class TestTimeAndDateNormalization:
    def test_normalize_time_valid(self):
        assert cec_control.normalize_time_str('7:05') == '07:05'
        assert cec_control.normalize_time_str(' 23:59 ') == '23:59'
        assert cec_control.normalize_time_str('00:00') == '00:00'
        assert cec_control.normalize_time_str('') is None
        assert cec_control.normalize_time_str(None) is None

    @pytest.mark.parametrize('bad', ['24:00', '12:60', 'abc', '12:5', '-1:00'])
    def test_normalize_time_invalid(self, bad):
        with pytest.raises(ValueError):
            cec_control.normalize_time_str(bad)

    def test_normalize_date_valid(self):
        assert cec_control.normalize_date_str('2026-05-01') == '2026-05-01'
        assert cec_control.normalize_date_str('') == ''
        assert cec_control.normalize_date_str(None) == ''

    @pytest.mark.parametrize('bad', ['2026-02-30', '01.05.2026', '2026-13-01', 'not-a-date'])
    def test_normalize_date_invalid(self, bad):
        with pytest.raises(ValueError):
            cec_control.normalize_date_str(bad)

    def test_format_pause_date_de(self):
        assert cec_control.format_pause_date_de('2026-12-24') == '24.12.2026'
        assert cec_control.format_pause_date_de('') == ''
        assert cec_control.format_pause_date_de('invalid') == ''


class TestPauseRangeLogic:
    def test_open_start_pause_until(self):
        assert cec_control.is_date_in_pause(date(2026, 7, 10), '2026-07-15') is True
        assert cec_control.is_date_in_pause(date(2026, 7, 15), '2026-07-15') is True
        assert cec_control.is_date_in_pause(date(2026, 7, 16), '2026-07-15') is False

    def test_von_bis_inclusive_range(self):
        assert cec_control.is_date_in_pause(date(2026, 7, 9), '2026-07-15', '2026-07-10') is False
        assert cec_control.is_date_in_pause(date(2026, 7, 10), '2026-07-15', '2026-07-10') is True
        assert cec_control.is_date_in_pause(date(2026, 7, 15), '2026-07-15', '2026-07-10') is True
        assert cec_control.is_date_in_pause(date(2026, 7, 16), '2026-07-15', '2026-07-10') is False

    def test_inverted_range_returns_false(self):
        assert cec_control.is_date_in_pause(date(2026, 7, 12), '2026-07-10', '2026-07-15') is False


class TestShouldBePoweredOn:
    def test_normal_day_window(self):
        assert cec_control.should_be_powered_on('06:59', '07:00', '18:00') is False
        assert cec_control.should_be_powered_on('07:00', '07:00', '18:00') is True
        assert cec_control.should_be_powered_on('17:59', '07:00', '18:00') is True
        assert cec_control.should_be_powered_on('18:00', '07:00', '18:00') is False

    def test_overnight_window(self):
        assert cec_control.should_be_powered_on('19:59', '20:00', '02:00') is False
        assert cec_control.should_be_powered_on('20:00', '20:00', '02:00') is True
        assert cec_control.should_be_powered_on('01:30', '20:00', '02:00') is True
        assert cec_control.should_be_powered_on('02:00', '20:00', '02:00') is False

    def test_on_without_off(self):
        assert cec_control.should_be_powered_on('08:00', '07:00', None) is True
        assert cec_control.should_be_powered_on('06:00', '07:00', None) is False
        assert cec_control.should_be_powered_on('10:00', None, '18:00') is False


class TestNextPowerTimes:
    def test_chronological_order_same_day(self):
        # Monday 2026-06-01 06:30
        now = datetime(2026, 6, 1, 6, 30)
        sched = {0: {'power_on_time': '07:00', 'power_off_time': '18:00'}}
        res = cec_control.get_next_power_times(sched, now=now)
        assert res['paused'] is False
        assert res['pause_scheduled'] is False
        assert [e['action'] for e in res['events']] == ['on', 'off']
        assert 'Heute' in res['next_on']
        assert '07:00' in res['next_on']

    def test_active_pause_skips_paused_days(self):
        # Monday 2026-06-01 06:30, paused Mon–Wed (2026-06-01..2026-06-03)
        now = datetime(2026, 6, 1, 6, 30)
        sched = {d: {'power_on_time': '07:00', 'power_off_time': '18:00'} for d in range(5)}
        res = cec_control.get_next_power_times(
            sched, now=now, paused_from='2026-06-01', paused_until='2026-06-03'
        )
        assert res['paused'] is True
        assert res['pause_scheduled'] is False
        assert '04.06.2026' in res['next_on']

    def test_future_scheduled_pause_flag(self):
        now = datetime(2026, 6, 1, 6, 30)
        sched = {d: {'power_on_time': '07:00', 'power_off_time': '18:00'} for d in range(5)}
        res = cec_control.get_next_power_times(
            sched, now=now, paused_from='2026-06-05', paused_until='2026-06-10'
        )
        assert res['paused'] is False
        assert res['pause_scheduled'] is True
        assert 'Heute' in res['next_on']
