"""Run from the integration repository with pytest."""
import numpy as np
from custom_components.solar_forecast_3d.geo import Horizon
from custom_components.solar_forecast_3d.local_surface import local_profile
from custom_components.solar_forecast_3d.shading import solar_disc_transmission

def profile():
    return Horizon((0,90,180,270),(0,0,0,12),48,80,1,limiting_distance_m=(0,0,0,55))

def test_connected_roof_and_distant_obstacle():
    z=np.full((640,640),48.)
    h=local_profile(profile(),({},z,z*0),0,0,48.15,0,80,())
    assert h.elevation_degrees==(0,0,0,12)

def test_raised_neighbour():
    z=np.full((640,640),48.)
    z[:,400:430]=53
    h=local_profile(profile(),({},z,z*0),0,0,48.15,0,80,())
    assert 24<h.elevation_degrees[1]<27
    assert h.elevation_degrees[3]==12

def test_tree_and_seasons():
    z=np.full((640,640),48.)
    t=z*0
    t[390:450,280:360]=59
    h=local_profile(profile(),({},z,t),0,0,48.15,0,80,())
    assert h.canopy_degrees[2]>40
    rays=solar_disc_transmission(h,[20,20,20],[180,180,90],[6,12,6])
    np.testing.assert_allclose(rays,[.12,.68,1.])

def test_surface_preserves_unknown_raised_object_and_canopy(monkeypatch):
    from affine import Affine
    from custom_components.solar_forecast_3d import local_surface as model
    height=np.zeros((160,160))
    rgb=np.zeros((160,160,4),dtype=np.uint8)
    height[20:30,20:30]=7  # raised object without vegetation evidence
    height[105:115,105:115]=8
    rgb[105:115,105:115,0]=30
    rgb[105:115,105:115,3]=180
    transform=Affine(.5,0,-40,0,-.5,40)
    monkeypatch.setattr(model,'projected_site',lambda site:(0,0,0))
    monkeypatch.setattr(model,'read_vegetation_tiff',lambda data,channels:(height if channels==1 else rgb,transform))
    monkeypatch.setattr(model,'read_surface_grid',lambda data:(np.full((80,80),40.),Affine(1,0,-40,0,-1,40)))
    faces=[{'kind':'roof','points':[[-4,-4,50],[4,-4,50],[4,4,50],[-4,4,50]]}]
    packet,solid,trees=model.surface(None,faces,b'',b'',b'')
    assert solid[320,320]==50
    assert solid[90,90]==47 and trees[90,90]==0
    assert solid[430,430]==40 and trees[430,430]==48
    assert packet['n']==640
