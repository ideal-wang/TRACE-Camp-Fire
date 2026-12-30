"""Georeferencing for the south-up arrays returned by CoupledFireReplay.

The source arrays are north-up. Replay flips the rows, but does not crop or
resample them. Native coordinates therefore come from the source affine, with
one explicit row reversal. """
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import numpy as np


@dataclass(frozen=True)
class FireGridGeometry:
    shape: tuple[int, int]
    transform: tuple[float, ...]
    metadata_path: str = ''

    def __post_init__(self):
        a,b,c,d,e,f=self.transform
        if a<=0 or e>=0 or b!=0 or d!=0:
            raise ValueError('Fire replay requires an unrotated north-up EPSG:4326 source affine')
        if min(self.shape)<=0 or not all(math.isfinite(v) for v in self.transform):
            raise ValueError('Invalid fire grid georeference')

    def check_shape(self, shape):
        if tuple(shape)!=self.shape:
            raise ValueError(f'Fire grid shape {tuple(shape)} differs from georeference {self.shape}')

    @property
    def lat_range(self):
        a,b,c,d,e,f=self.transform
        return (f+self.shape[0]*e,f)

    @property
    def lon_range(self):
        a,b,c,d,e,f=self.transform
        return (c,c+self.shape[1]*a)

    def index(self, lat, lon, shape, clip=False):
        self.check_shape(shape)
        a,b,c,d,e,f=self.transform
        native_r=math.floor((float(lat)-f)/e)
        col=math.floor((float(lon)-c)/a)
        row=self.shape[0]-1-native_r
        if clip:
            row=max(0,min(self.shape[0]-1,row));col=max(0,min(self.shape[1]-1,col))
        return row,col

    def contains(self,lat,lon):
        r,c=self.index(lat,lon,self.shape)
        return 0<=r<self.shape[0] and 0<=c<self.shape[1]

    def coordinates(self,rows,cols,shape):
        self.check_shape(shape)
        a,b,c,d,e,f=self.transform
        native_r=self.shape[0]-1-np.asarray(rows)
        return f+(native_r+.5)*e,c+(np.asarray(cols)+.5)*a

    def describe(self):
        return {'mode':'native','metadata_path':self.metadata_path,'source_crs':'EPSG:4326',
                'source_transform':list(self.transform),'shape':list(self.shape),
                'replay_orientation':'south_up_after_flipud','pixel_coordinates':'centers',
                'lat_range':list(self.lat_range),'lon_range':list(self.lon_range)}


def mapping_mode(settings=None):
    mode=os.environ.get('CAMPFIRE_FIRE_MAPPING_MODE',getattr(settings,'fire_mapping_mode','native'))
    if mode != 'native':
        raise ValueError(f'Expected native fire mapping, received: {mode!r}')
    return mode


def load_fire_geometry(data_dir, shape=None, settings=None, metadata_path=None):
    mapping_mode(settings)
    path=Path(metadata_path or getattr(settings,'fire_georeference_path',None) or Path(data_dir)/'georeference.json')
    if not path.is_file():
        raise FileNotFoundError(f'Native fire mapping requires source georeference metadata: {path}')
    data=json.loads(path.read_text(encoding='utf-8'))
    if data['crs']!='EPSG:4326' or data['source_orientation']!='north_up':
        raise ValueError('Unsupported fire source CRS or orientation; explicit reprojection is required')
    geometry=FireGridGeometry(tuple(data['shape']),tuple(data['transform']),str(path.resolve()))
    if shape is not None: geometry.check_shape(shape)
    return geometry


def bind_road_fire_geometry(engine, geometry):
    """Bind the exact same geometry used by household observations to road queries.

    Keep the road's existing local metric reference latitude and static road
    geometry unchanged, so the repair does not alter unrelated distance metrics.
    """
    manager=engine.road_state_manager
    manager.fire_geometry=geometry
    if geometry is not None:
        manager.lat_range=geometry.lat_range
        manager.lon_range=geometry.lon_range
    manager._active_tree=None
    manager._active_cache_id=None
