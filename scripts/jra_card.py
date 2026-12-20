"""JRA出馬表の開催・レース見出し。DBを使わず出馬表取得と当日の馬場照合で共用する。"""
import html
import re

BASE = 'https://www.jra.go.jp/JRADB/'
VENUE_NAMES = {'東京': '05', '中山': '06', '中京': '07', '京都': '08', '阪神': '09'}
VENUES = {code: name for name, code in VENUE_NAMES.items()}
WEATHER = ('晴', '曇', '雨', '小雨', '雪', '小雪')
GOING = ('良', '稍重', '重', '不良')


def strip_tags(s):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


def parse_links(s, page):
    """[(cname, text)] for doAction('/JRADB/<page>', cname) anchors."""
    out = []
    for m in re.finditer(r"doAction\(\s*'/JRADB/" + page + r"'\s*,\s*'([^']+)'\s*\)[^>]*>(.*?)</a>", s, re.S):
        out.append((m.group(1), strip_tags(m.group(2))))
    return out


def course_of(detail):
    """(surface, JV-Data track code) of a flat course. Wording it does not know is an error, never a guess."""
    dirt, right, outer = 'ダート' in detail, '右' in detail, '外' in detail
    if dirt == ('芝' in detail) or right == ('左' in detail) or re.search('→|直|障', detail):
        raise ValueError(f'コースの表記を判定できません：（{detail}）')
    if dirt:
        return 'ダート', 24 if right else 23
    return '芝', (18 if outer else 17) if right else (12 if outer else 11)


def parse_race_header(block):
    t = {}
    m = re.search(r'(\d{4})年(\d+)月(\d+)日.*?(\d+)回(\S+?)(\d+)日', strip_tags(block[:block.find('<thead')]))
    if m:
        t['date'] = f'{int(m.group(1)):04d}{int(m.group(2)):02d}{int(m.group(3)):02d}'
        t['kai'], t['venue'], t['nichi'] = int(m.group(4)), m.group(5), int(m.group(6))
    m = re.search(r'class="race_name">(.*?)<span class="grade_icon', block, re.S) or re.search(r'class="race_name">(.*?)</span>', block, re.S)
    t['name'] = strip_tags(m.group(1)) if m else ''
    t['grade1'] = 'icon_grade_g1' in block
    m = re.search(r'コース：</span>([\d,]+)<span class="unit">メートル</span><span class="detail">（([^）]*)）', block)
    if m:
        t['distance'] = int(m.group(1).replace(',', ''))
        detail = m.group(2)
        t['detail'] = detail
        try:
            t['surface'], t['trackCode'] = course_of(detail)
        except ValueError as e:     # a jump race on the same page may be worded otherwise; to_snapshot stops if it is the GI itself
            t['courseError'] = str(e)
    return t


def race_id(date_s, venue, kai, nichi, number):
    return f'{date_s}{venue}{kai:02d}{nichi:02d}{number:02d}'
