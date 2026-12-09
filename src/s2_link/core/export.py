"""Light GeoTIFF export (DESIGN §4). No qgis imports (GDAL is used directly).

1. Encode in Earth Engine: clamp to the storage range, scale to an integer type, fill masked pixels with NoData.
2. Download on an exact UTM pixel grid (crs_transform + dimensions), in tiles below the getDownloadURL limit,
   at most 4 in parallel, with retries.
3. Mosaic (VRT) -> GTiff in memory with scale / offset / NoData / metadata -> Cloud-Optimised GeoTIFF
   (DEFLATE level 9, predictor 2 for integers / 3 for floats, 512 px blocks, overviews).
"""

import concurrent.futures as cf
import math
import os
import time
import urllib.error
import urllib.request
import uuid

from osgeo import gdal

from .indices import PRECISIONS

MAX_REQUEST_BYTES = 32 * 1024 * 1024     # getDownloadURL refuses > 48 MiB (uncompressed); stay well below
MAX_SIDE = 10000                         # pixels per tile side (the hard limit is 32 768)
MAX_PARALLEL = 4
RETRY_WAITS = (2, 4, 8, 16)

gdal.UseExceptions()


# ---- encoding in Earth Engine ------------------------------------------------------------------------------------
def encode(ee, img, idx, precision):
    """Scaled-integer (or float) image ready for download. Masked pixels become NoData."""
    p = PRECISIONS[precision]
    x = img.clamp(idx.lo, idx.hi)
    if precision == 'int16':
        return x.multiply(10000).round().toInt16().unmask(p['nodata'], False)
    if precision == 'uint8':
        if not idx.uint8_ok:
            raise ValueError(f'{idx.key} does not fit UInt8 (range {idx.lo}…{idx.hi}); use Int16.')
        return x.add(1).multiply(100).round().toUint8().unmask(p['nodata'], False)
    return x.toFloat().unmask(p['nodata'], False)


def encode_count(ee, count_img):
    return count_img.unmask(65535, False).toUint16()


# ---- grid and tiles ----------------------------------------------------------------------------------------------
def grid(bbox_utm, px):
    """Snap the UTM bbox (xmin, ymin, xmax, ymax) to the pixel grid. Returns (x0, y1, width, height)."""
    xmin, ymin, xmax, ymax = bbox_utm
    x0 = math.floor(xmin / px) * px
    y1 = math.ceil(ymax / px) * px
    w = max(1, int(math.ceil((xmax - x0) / px)))
    h = max(1, int(math.ceil((y1 - ymin) / px)))
    return x0, y1, w, h


def plan_tiles(bbox_utm, px, bytes_per_px):
    """[(x0, y1, w, h)] tiles covering the grid, each below MAX_REQUEST_BYTES and MAX_SIDE."""
    x0, y1, w, h = grid(bbox_utm, px)
    max_px = MAX_REQUEST_BYTES // max(1, bytes_per_px)
    side = int(min(MAX_SIDE, math.floor(math.sqrt(max_px))))
    nx, ny = math.ceil(w / side), math.ceil(h / side)
    tw, th = math.ceil(w / nx), math.ceil(h / ny)
    tiles = []
    for j in range(ny):
        for i in range(nx):
            tx0 = x0 + i * tw * px
            ty1 = y1 - j * th * px
            ww = min(tw, w - i * tw)
            hh = min(th, h - j * th)
            if ww > 0 and hh > 0:
                tiles.append((tx0, ty1, ww, hh))
    return tiles, (w, h)


def _download_url(ee, img, epsg, px, tile):
    tx0, ty1, w, h = tile
    return img.getDownloadURL({
        'crs': f'EPSG:{epsg}',
        'crs_transform': [px, 0, tx0, 0, -px, ty1],
        'dimensions': f'{w}x{h}',
        'format': 'GEO_TIFF',
    })


def _fetch(url, path, check_cancel=None):
    if not str(url).startswith('https://'):          # only Earth Engine's https download addresses
        raise ValueError('Refusing a non-https download address.')
    last = None
    for wait in (0,) + RETRY_WAITS:
        if wait:
            time.sleep(wait)
        if check_cancel:
            check_cancel()
        try:
            with _https_opener().open(url, timeout=600) as r, open(path, 'wb') as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            return
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                body = e.read().decode('utf-8', 'replace')[:300]
                raise RuntimeError(f'Earth Engine download failed ({e.code}): {body}') from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
    raise RuntimeError(f'Earth Engine download failed after retries: {last}')


def _https_opener():
    """A URL opener that can only speak https (no file://, ftp:// or plain http:// handler is installed)."""
    o = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(), urllib.request.UnknownHandler(),
              urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPRedirectHandler(),
              urllib.request.HTTPErrorProcessor()):
        o.add_handler(h)
    return o


def download(ee, img, epsg, px, bbox_utm, bytes_per_px, workdir, check_cancel=None, progress=None):
    """Download img on the UTM grid into tiles; returns the list of tile paths."""
    tiles, _ = plan_tiles(bbox_utm, px, bytes_per_px)
    os.makedirs(workdir, exist_ok=True)
    paths = [os.path.join(workdir, f'tile_{k:03d}_{uuid.uuid4().hex[:6]}.tif') for k in range(len(tiles))]
    done = [0]

    def job(k):
        if check_cancel:
            check_cancel()
        url = _download_url(ee, img, epsg, px, tiles[k])
        _fetch(url, paths[k], check_cancel)
        done[0] += 1
        if progress:
            progress(done[0], len(tiles))
        return paths[k]

    with cf.ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(tiles))) as pool:
        list(pool.map(job, range(len(tiles))))
    return paths


# ---- local COG -----------------------------------------------------------------------------------------------
def write_cog(tile_paths, dst, precision, band_name, metadata, is_count=False):
    """Mosaic the tiles and write a Cloud-Optimised GeoTIFF with scale / offset / NoData / metadata."""
    if is_count:
        dtype, scale, offset, nodata, predictor = 'UInt16', 1.0, 0.0, 65535, 2
    else:
        p = PRECISIONS[precision]
        dtype, scale, offset, nodata = p['dtype'], p['scale'], p['offset'], p['nodata']
        predictor = 3 if dtype == 'Float32' else 2
    if os.path.exists(dst + '.aux.xml'):          # stale statistics of an older version of this file
        os.remove(dst + '.aux.xml')
    mem_vrt = f'/vsimem/{uuid.uuid4().hex}.vrt'
    mem_tif = f'/vsimem/{uuid.uuid4().hex}.tif'
    try:
        gdal.BuildVRT(mem_vrt, tile_paths)
        gdal.Translate(mem_tif, mem_vrt, format='GTiff', outputType=gdal.GetDataTypeByName(dtype),
                       noData=nodata)
        ds = gdal.Open(mem_tif, gdal.GA_Update)
        b = ds.GetRasterBand(1)
        if nodata is not None:
            b.SetNoDataValue(nodata)
        b.SetScale(scale)
        b.SetOffset(offset)
        b.SetDescription(band_name)
        ds.SetMetadata({k: str(v) for k, v in metadata.items()})
        ds.FlushCache()
        ds = None
        if os.path.exists(dst):
            os.remove(dst)
        gdal.Translate(dst, mem_tif, format='COG', creationOptions=[
            'COMPRESS=DEFLATE', f'PREDICTOR={predictor}', 'LEVEL=9', 'BLOCKSIZE=512',
            'OVERVIEWS=AUTO', 'OVERVIEW_RESAMPLING=AVERAGE', 'BIGTIFF=IF_SAFER'])
    finally:
        for f in (mem_vrt, mem_tif):
            try:
                gdal.Unlink(f)
            except RuntimeError:
                pass
    return os.path.getsize(dst)


def raster_stats(path):
    """(min, max, mean, valid_fraction) in real index units (scale/offset applied). Writes no .aux.xml."""
    import numpy as np
    ds = gdal.Open(path)
    b = ds.GetRasterBand(1)
    scale = b.GetScale() or 1.0
    offset = b.GetOffset() or 0.0
    nd = b.GetNoDataValue()
    a = b.ReadAsArray()
    ds = None
    valid = a != nd if nd is not None else np.ones(a.shape, bool)
    n = int(valid.sum())
    if n == 0:
        return (float('nan'), float('nan'), float('nan'), 0.0)
    v = a[valid].astype('float64') * scale + offset
    return (float(v.min()), float(v.max()), float(v.mean()), n / a.size)
