"""Georeference the map layers and draw the map frames."""
from settings import *
from canvas import clock,minutes
from functools import lru_cache
import math
import geopandas as gpd
import numpy as np
import rasterio
from pyproj import Transformer
from matplotlib.patches import PathPatch
from matplotlib.path import Path as MplPath
from shapely import get_parts
from shapely.geometry.polygon import orient

@lru_cache(maxsize=1)
def spatial_basemap(gis):
    with rasterio.open(gis/'03_terrain'/'Fig4_Paradise_USGSTopo.tif') as raster:
        image = np.moveaxis(raster.read(),0,-1)
        projector = Transformer.from_crs(4326,raster.crs,always_xy=True)
        return image,raster.bounds,projector


@lru_cache(maxsize=1)
def town_rings(gis):
    town = gpd.read_file(gis/'02_reference/Paradise.shp').to_crs(4326)
    polygons = [orient(part) for part in get_parts(town.geometry.to_numpy())]
    return [np.asarray(ring.coords) for polygon in polygons
            for ring in (polygon.exterior, *polygon.interiors)]


def map_box(i,road=False):
    left,right = TILES[i]
    top = 1081 if road else 211
    west,south,east,north = DETAIL_EXTENT
    height = round((right-left)*(north-south)/(east-west))
    return left,top,right,top+height


def project(gis,lon,lat,i,road=False):
    # Project the data into the same coordinate system as the captured map.
    _,(west,south,east,north),projector = spatial_basemap(gis)
    left,top,right,bottom = map_box(i,road)
    x,y = projector.transform(lon,lat)
    return (left+(x-west)*(right-left)/(east-west),
            top+(north-y)*(bottom-top)/(north-south))


def frame(gis,c,i,road=False):
    left,top,right,bottom = map_box(i,road)
    image,_,_ = spatial_basemap(gis)
    c.image(image,(left,top,right,bottom)).set_alpha(0.8)
    border = c.rect(left,top,right-left,bottom-top,'none','#000',3.4)
    border.set_zorder(1000)
    rings = []
    for coords in town_rings(gis):
        x,y = project(gis,coords[:,0],coords[:,1],i,road)
        rings.append(MplPath(np.column_stack((x,y)),closed=True))
    town = PathPatch(MplPath.make_compound_path(*rings),
                     facecolor=(1,1,1,1.0),edgecolor='#000',
                     linewidth=4*72/DPI,linestyle='solid',zorder=c.z())
    town.set_gid(f'paradise_town_{"b" if road else "a"}_{i}')
    c.ax.add_patch(town)
    town.set_clip_path(border)
    if i==0:
        x=left+69
        c.line([x,x],[top+66,top+122],NAVY,6.2,solid_capstyle='round')
        c.ax.fill([x-14,x,x+14],[top+72,top+44,top+72],color=NAVY,lw=0,zorder=c.z())
        c.text(x,top+161,'N',43.5,ha='center',color=NAVY,bold=True)
    return border
