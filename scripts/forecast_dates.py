"""正式予想の対象日 D と、出馬表を含める排他的上限 D+1。"""
from datetime import date, timedelta
import re


def _date(day):
    if not isinstance(day, str) or not re.fullmatch('[0-9]{8}', day):
        raise ValueError(f'日付は YYYYMMDD で指定してください: {day!r}')
    return date.fromisoformat(day)


def year_for(day):
    """DB の KAISAI_NEN は 4 桁の文字列。"""
    _date(day)
    return day[:4]


def card_day(exclusive):
    return (_date(exclusive) - timedelta(days=1)).strftime('%Y%m%d')


def race_day(code, value):
    """--race の対象日を必須にし、開催 ID と照合する。"""
    if not isinstance(value, str) or not re.fullmatch('[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        raise ValueError('--race には対象日の --today が必要です (YYYY-MM-DD)')
    day = value.replace('-', '')
    _date(day)
    if not re.fullmatch('[0-9]{16}', code) or code[:8] != day:
        raise ValueError(f'開催 ID {code} と対象日 {day} が一致しません')
    return day


def check_card(code, day, exclusive):
    if race_day(code, day) != card_day(exclusive):
        raise ValueError(f'{code} の出馬表には対象日の翌日を指定してください: {exclusive}')


def history_mask(dates, day):
    """日付列と対象日はともに YYYYMMDD。発走前の履歴は D 未満に限る。"""
    return dates < day


def card_mask(dates, is_target, day):
    return history_mask(dates, day) | is_target
