"""Figure 4 layout and map projection."""
DPI = 420
TEXT_SCALE = 1.0
UTM = "EPSG:32610"
DETAIL_EXTENT = (612880., 4397540., 624410., 4407250.)
NAVY = '#10233c'
INK = '#172337'
SLATE = '#435367'
GRID = '#d6dee6'
TILES = ((672,1412),(1412,2152),(2152,2892))
COLS = tuple((left+right)/2 for left,right in TILES)
