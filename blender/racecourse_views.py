"""Reference number -> asset name, builder and direction from subject to camera."""

STUDIES = {
    '09': ('hanshin_stand', 'grandstands', (-.115, -1, .125)),
    '10': ('racecourse', 'raceway', (0, -1, .72)),
    '11': ('start_gate', 'trackside', (.15, -1, .13)),
    '12': ('distance_signs', 'trackside', (0, -1, .16)),
    '13': ('finish_post', 'trackside', (0, -1, .155)),
    '14': ('dirt', 'raceway', (.785, -1, .65)),
    '15': ('spectators', 'grandstands', (.070, -1, .224)),
    '16': ('infield_board', 'grandstands', (-.065, -1, .19)),
    '17': ('banked_turn', 'raceway', (.31, -1, .37)),
    '18': ('zelkova', 'nursery', (0, -1, .10)),
    '19': ('evergreens', 'nursery', (0, -1, .075)),
    '20': ('shrubs', 'nursery', (0, -1, .22)),
    '21': ('seasonal', 'nursery', (0, -1, .06)),
    '22': ('banners', 'trackside', (0, -1, .195)),
    '23': ('venue_stands', 'grandstands', (-.105, -1, .108)),
    '24': ('winter', 'nursery', (0, -1, .12)),
    '25': ('landmark', 'nursery', (0, -1, .045)),
    '26': ('starting_chute', 'raceway', (0, -1, 1.28)),
}

# Target fraction of the frame; positive displacement leaves room above.
FRAMING = {
    '09': (.975, .046), '10': (.975, .0), '11': (.975, .027),
    '12': (.919, .0), '13': (.968, .0), '14': (.967, .0),
    '15': (.968, .118), '16': (.971, .054), '17': (.971, .0),
    '18': (.963, .0), '19': (.964, .0), '20': (.96, .0),
    '21': (.968, .0), '22': (.984, .082), '23': (.975, .0),
    '24': (.963, .0), '25': (.971, .0), '26': (.966, .0)
}
