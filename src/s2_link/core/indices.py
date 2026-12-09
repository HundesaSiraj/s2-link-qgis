"""The index catalogue (DESIGN §3). Sentinel-2 L2A harmonized, reflectance = DN × 1e-4. No qgis imports.

Adding an index = adding one entry to CATALOGUE. Each formula works on a masked reflectance image (bands B2…B12).
"""

from dataclasses import dataclass, field

GROUPS = ('Water', 'Vegetation', 'Water quality (relative)', 'Moisture & drought', 'Land & fire')

# Colour-blind-safe palettes, low -> high (data colours, not brand colours)
PAL_VEG = ['#8c510a', '#d8b365', '#f6e8c3', '#c7eae5', '#5ab4ac', '#01665e']        # BrBG
PAL_WATER = ['#a6611a', '#dfc27d', '#f5f5f5', '#80cdc1', '#2c7fb8', '#08306b']      # sand -> blue
PAL_MOIST = ['#8c510a', '#d8b365', '#f6e8c3', '#c6dbef', '#6baed6', '#08519c']
PAL_QUAL = ['#440154', '#3b528b', '#21918c', '#5ec962', '#fde725']                  # viridis
PAL_BURN = ['#b2182b', '#ef8a62', '#fddbc7', '#d1e5f0', '#67a9cf', '#2166ac']        # RdBu (low NBR = burnt)
PAL_BUILT = ['#2166ac', '#67a9cf', '#f7f7f7', '#f4a582', '#b2182b']                  # high = built / bare


@dataclass(frozen=True)
class Index:
    key: str
    label: str
    group: str
    formula: str
    bands: tuple
    lo: float                 # storage range (clamped)
    hi: float
    native_px: int
    palette: tuple
    vis: tuple                # (min, max) default display stretch
    low_word: str
    high_word: str
    description: str
    reference: str
    water_only: bool = False  # NDTI / NDCI: meaningful over water only
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def uint8_ok(self):
        """UInt8 stores round((v+1)*100): only for indices inside [-1, 1.54]."""
        return self.lo >= -1.0 and self.hi <= 1.54

    def compute(self, img):
        """img: masked reflectance (0–1) with bands B2…B12 -> single band named self.key (float)."""
        return _FORMULAS[self.key](img).rename(self.key).toFloat()


def _nd(a, b):
    return lambda i: i.normalizedDifference([a, b])


def _expr(expr, **bands):
    def f(i):
        return i.expression(expr, {k: i.select(v) for k, v in bands.items()})
    return f


_FORMULAS = {
    'NDVI': _nd('B8', 'B4'),
    'SAVI': _expr('1.5 * (N - R) / (N + R + 0.5)', N='B8', R='B4'),
    'MSAVI2': _expr('(2 * N + 1 - sqrt((2 * N + 1) ** 2 - 8 * (N - R))) / 2', N='B8', R='B4'),
    'EVI': _expr('2.5 * (N - R) / (N + 6 * R - 7.5 * B + 1)', N='B8', R='B4', B='B2'),
    'GNDVI': _nd('B8', 'B3'),
    'NDRE': _nd('B8A', 'B5'),
    'NDWI': _nd('B3', 'B8'),
    'MNDWI': _nd('B3', 'B11'),
    'AWEInsh': _expr('4 * (G - S1) - (0.25 * N + 2.75 * S2)', G='B3', S1='B11', N='B8', S2='B12'),
    'AWEIsh': _expr('B + 2.5 * G - 1.5 * (N + S1) - 0.25 * S2', B='B2', G='B3', N='B8', S1='B11', S2='B12'),
    'NDMI': _nd('B8', 'B11'),
    'NDTI': _nd('B4', 'B3'),
    'NDCI': _nd('B5', 'B4'),
    'NBR': _nd('B8', 'B12'),
    'NDBI': _nd('B11', 'B8'),
    'BSI': _expr('((S1 + R) - (N + B)) / ((S1 + R) + (N + B))', S1='B11', R='B4', N='B8', B='B2'),
}

CATALOGUE = [
    # ---- Water ----
    Index('NDWI', 'NDWI (McFeeters, open water)', 'Water', '(B3 − B8) / (B3 + B8)', ('B3', 'B8'),
          -1, 1, 10, tuple(PAL_WATER), (-0.6, 0.6), 'dry land', 'open water',
          'Open-water index from green and near-infrared; water is above 0.', 'McFeeters 1996'),
    Index('MNDWI', 'MNDWI (modified water index)', 'Water', '(B3 − B11) / (B3 + B11)', ('B3', 'B11'),
          -1, 1, 20, tuple(PAL_WATER), (-0.6, 0.6), 'dry land', 'open water',
          'Water index with short-wave infrared; separates water from built-up land better than NDWI.', 'Xu 2006'),
    Index('AWEInsh', 'AWEI nsh (water, no shadow)', 'Water', '4·(B3 − B11) − (0.25·B8 + 2.75·B12)',
          ('B3', 'B8', 'B11', 'B12'), -3, 3, 20, tuple(PAL_WATER), (-1.0, 1.0), 'dry land', 'open water',
          'Automated water extraction index for areas without dark shadows; water is above 0.', 'Feyisa et al. 2014'),
    Index('AWEIsh', 'AWEI sh (water, with shadow)', 'Water', 'B2 + 2.5·B3 − 1.5·(B8 + B11) − 0.25·B12',
          ('B2', 'B3', 'B8', 'B11', 'B12'), -3, 3, 20, tuple(PAL_WATER), (-0.5, 0.5), 'dry land', 'open water',
          'Water index that also suppresses mountain and building shadows; water is above 0.', 'Feyisa et al. 2014'),
    # ---- Vegetation ----
    Index('NDVI', 'NDVI (vegetation)', 'Vegetation', '(B8 − B4) / (B8 + B4)', ('B4', 'B8'),
          -1, 1, 10, tuple(PAL_VEG), (-0.2, 0.9), 'bare / water', 'dense vegetation',
          'Green-vegetation vigour and cover; the most used vegetation index.', 'Rouse et al. 1974'),
    Index('SAVI', 'SAVI (soil-adjusted vegetation)', 'Vegetation', '1.5·(B8 − B4) / (B8 + B4 + 0.5)', ('B4', 'B8'),
          -1.5, 1.5, 10, tuple(PAL_VEG), (-0.1, 0.8), 'bare soil', 'dense vegetation',
          'Like NDVI but less affected by bright soil; good for sparse, dry-land vegetation.', 'Huete 1988'),
    Index('MSAVI2', 'MSAVI2 (modified SAVI)', 'Vegetation', '(2·B8 + 1 − √((2·B8 + 1)² − 8·(B8 − B4))) / 2',
          ('B4', 'B8'), -1, 1, 10, tuple(PAL_VEG), (-0.1, 0.8), 'bare soil', 'dense vegetation',
          'Self-adjusting soil correction; for early crops and low vegetation cover.', 'Qi et al. 1994'),
    Index('EVI', 'EVI (enhanced vegetation)', 'Vegetation', '2.5·(B8 − B4) / (B8 + 6·B4 − 7.5·B2 + 1)',
          ('B2', 'B4', 'B8'), -1, 2.5, 10, tuple(PAL_VEG), (-0.1, 0.9), 'bare / water', 'dense vegetation',
          'Vegetation index that saturates less over dense canopy and corrects for haze.', 'Huete et al. 2002'),
    Index('GNDVI', 'GNDVI (green NDVI)', 'Vegetation', '(B8 − B3) / (B8 + B3)', ('B3', 'B8'),
          -1, 1, 10, tuple(PAL_VEG), (-0.2, 0.9), 'bare / water', 'high chlorophyll',
          'NDVI with the green band; more sensitive to leaf chlorophyll.', 'Gitelson et al. 1996'),
    Index('NDRE', 'NDRE (red-edge)', 'Vegetation', '(B8A − B5) / (B8A + B5)', ('B5', 'B8A'),
          -1, 1, 20, tuple(PAL_VEG), (-0.1, 0.6), 'low', 'high chlorophyll',
          'Red-edge index for crop nitrogen and chlorophyll in mid and late season.', 'Barnes et al. 2000'),
    # ---- Water quality (relative) ----
    Index('NDTI', 'NDTI (turbidity, relative)', 'Water quality (relative)', '(B4 − B3) / (B4 + B3)', ('B3', 'B4'),
          -1, 1, 10, tuple(PAL_QUAL), (-0.3, 0.3), 'clear water', 'turbid water',
          'Relative turbidity of water (not NTU). Masked to water (MNDWI > 0).', 'Lacaux et al. 2007',
          water_only=True),
    Index('NDCI', 'NDCI (chlorophyll-a, relative)', 'Water quality (relative)', '(B5 − B4) / (B5 + B4)',
          ('B4', 'B5'), -1, 1, 20, tuple(PAL_QUAL), (-0.2, 0.4), 'low', 'high chlorophyll',
          'Relative chlorophyll-a / algae in water (not mg/m³). Masked to water (MNDWI > 0).',
          'Mishra & Mishra 2012', water_only=True),
    # ---- Moisture & drought ----
    Index('NDMI', 'NDMI (Gao, vegetation / soil moisture)', 'Moisture & drought', '(B8 − B11) / (B8 + B11)',
          ('B8', 'B11'), -1, 1, 20, tuple(PAL_MOIST), (-0.4, 0.6), 'dry', 'moist',
          'Moisture of vegetation and soil (Gao\'s "NDWI"); drought and irrigation monitoring.', 'Gao 1996'),
    # ---- Land & fire ----
    Index('NBR', 'NBR (burn ratio)', 'Land & fire', '(B8 − B12) / (B8 + B12)', ('B8', 'B12'),
          -1, 1, 20, tuple(PAL_BURN), (-0.5, 0.8), 'burnt / bare', 'healthy vegetation',
          'Burn severity and fire scars (compare before and after a fire).', 'Key & Benson 2006'),
    Index('NDBI', 'NDBI (built-up)', 'Land & fire', '(B11 − B8) / (B11 + B8)', ('B8', 'B11'),
          -1, 1, 20, tuple(PAL_BUILT), (-0.5, 0.4), 'vegetation / water', 'built-up / bare',
          'Built-up and bare surfaces are high; vegetation and water are low.', 'Zha et al. 2003'),
    Index('BSI', 'BSI (bare soil)', 'Land & fire', '((B11 + B4) − (B8 + B2)) / ((B11 + B4) + (B8 + B2))',
          ('B2', 'B4', 'B8', 'B11'), -1, 1, 20, tuple(PAL_BUILT), (-0.4, 0.4), 'vegetated', 'bare soil',
          'Bare-soil index; erosion, land degradation and fallow fields.', 'Rikimaru et al. 2002'),
]

BY_KEY = {i.key: i for i in CATALOGUE}

PRESETS = {
    'Water management': ['MNDWI', 'NDWI', 'AWEIsh', 'NDMI', 'NDTI', 'NDCI'],
    'Vegetation': ['NDVI', 'SAVI', 'EVI', 'NDRE'],
}

# Export precision (DESIGN §4)
PRECISIONS = {
    'int16': {'label': 'Compact: Int16 (step 0.0001)', 'dtype': 'Int16', 'scale': 1e-4, 'offset': 0.0,
              'nodata': -32768, 'bytes': 2},
    'uint8': {'label': 'Smallest: UInt8 (step 0.01)', 'dtype': 'Byte', 'scale': 0.01, 'offset': -1.0,
              'nodata': 255, 'bytes': 1},
    'float32': {'label': 'Full: Float32', 'dtype': 'Float32', 'scale': 1.0, 'offset': 0.0,
                'nodata': -9999.0, 'bytes': 4},
}
