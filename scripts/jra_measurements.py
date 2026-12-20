"""Read JRA's Shift_JIS-decoded _data_cushion and _data_moist fragments for one meeting day."""
from datetime import timedelta
import math
import re
from xml.etree import ElementTree as ET


def _children(parent, name):
    return [node for node in parent if name in node.get('class', '').split()]


def _one(parent, name):
    nodes = _children(parent, name)
    if len(nodes) != 1:
        raise ValueError(f'JRA馬場情報の {name} 欄が {len(nodes)} 件です')
    return nodes[0]


def _text(parent, name):
    return ''.join(_one(parent, name).itertext()).strip()


def _latest(html, venue, at, label):
    # JRA sends balanced div fragments. Keep the venue and each measurement strictly scoped.
    try:
        root = ET.fromstring(f'<data>{html}</data>')
    except ET.ParseError as exc:
        raise ValueError(f'JRAの{label}データを読み取れません') from exc
    sections = [node for node in root.iter('div') if node.get('title') == venue]
    if len(sections) != 1:
        raise ValueError(f'{label}の{venue}欄が {len(sections)} 件です')
    section = sections[0]
    key = section.get('id', '')
    if not re.fullmatch('rc[ABC]', key) or sum(n.get('id') == key for n in root.iter()) != 1:
        raise ValueError(f'{label}の{venue}の場IDが不正または重複しています（{key}）')
    today = {}
    for row in _children(section, 'unit'):
        stamp = _text(row, 'time')
        m = re.fullmatch(r'(\d{1,2})月(\d{1,2})日（([月火水木金土日])曜）(\d{1,2})時(\d{2})分', stamp)
        if not m:
            raise ValueError(f'{venue}の{label}の測定時刻が不明です（{stamp}）')
        if (int(m[1]), int(m[2])) != (at.month, at.day):
            continue
        when = at.replace(hour=int(m[4]), minute=int(m[5]), second=0, microsecond=0)
        if m[3] != '月火水木金土日'[at.weekday()] or when > at or when in today:
            raise ValueError(f'{venue}の{label}の測定日時が不正または重複しています（{stamp}）')
        today[when] = row
    if not today:
        raise ValueError(f'{at.date()} {venue}の{label}がありません')
    latest = max(today)
    return key, latest.isoformat(), today[latest]


def _number(row, name):
    value = _text(row, name)
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value):
        raise ValueError(f'JRA馬場情報の {name} が数値ではありません（{value}）')
    number = float(value)
    if not math.isfinite(number) or not (number > 0 if name == 'cushion' else 0 <= number <= 100):
        raise ValueError(f'JRA馬場情報の {name} の値が不正です（{value}）')
    return number


def parse_measurements(cushion_html, moist_html, venue, at):
    """Select the latest observation of each kind on the race date, before or at the JST retrieval time."""
    if at.utcoffset() != timedelta(hours=9):
        raise ValueError('JRA測定記録の取得日時は日本時間で指定してください')
    c_id, c_time, c_row = _latest(cushion_html, venue, at, 'クッション値')
    m_id, m_time, m_row = _latest(moist_html, venue, at, '含水率')
    if c_id != m_id:
        raise ValueError(f'{venue}の場IDが異なります（クッション値 {c_id}、含水率 {m_id}）')
    moisture = {'measuredAt': m_time}
    for surface in ('turf', 'dirt'):
        row = _one(m_row, surface)
        moisture[surface] = {'goal': _number(row, 'mg'), 'corner4': _number(row, 'm4c')}
    if _children(m_row, 'moist_caution'):
        moisture['note'] = _text(m_row, 'moist_caution')
    return {'turfCushion': {'measuredAt': c_time, 'value': _number(c_row, 'cushion')},
            'moisturePercent': moisture}
