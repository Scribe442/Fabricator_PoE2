"""Render an OBJ: top view coloured by height, plus a 3D view.
Usage: python tools/render_obj.py IN.obj OUT.png "title" [grid_units]
"""
import sys, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
def load(path):
    V=[];F=[]
    for l in open(path):
        if l.startswith('v '): V.append(list(map(float,l.split()[1:4])))
        elif l.startswith('f '): F.append([int(x.split('/')[0])-1 for x in l.split()[1:4]])
    return np.array(V),np.array(F)
def render(obj,png,title,grid=250,max3d=60000):
    V,F=load(obj); tris=V[F]
    fig=plt.figure(figsize=(17,8))
    ax=fig.add_subplot(1,2,1)
    zc=tris[:,:,2].max(1); o=np.argsort(zc)
    ax.add_collection(PolyCollection(tris[o][:,:,:2],facecolors=plt.cm.viridis(np.clip((zc[o]-np.percentile(zc,1))/(np.ptp(zc)+1e-9),0,1)),edgecolor='none'))
    ax.set_xlim(V[:,0].min(),V[:,0].max()); ax.set_ylim(V[:,1].min(),V[:,1].max()); ax.set_aspect('equal')
    if grid:
        for x in np.arange(0,V[:,0].max()+1,grid): ax.axvline(x,color='r',lw=0.6)
        for y in np.arange(0,V[:,1].max()+1,grid): ax.axhline(y,color='r',lw=0.6)
    ax.set_title('top view (colour = height, red = tile grid)')
    ax=fig.add_subplot(1,2,2,projection='3d')
    sel=tris if len(tris)<=max3d else tris[np.random.default_rng(0).choice(len(tris),max3d,replace=False)]
    n=np.cross(sel[:,1]-sel[:,0],sel[:,2]-sel[:,0]); n/=np.linalg.norm(n,axis=1,keepdims=True)+1e-9
    ax.add_collection3d(Poly3DCollection(sel,facecolors=plt.cm.gray(0.25+0.75*np.abs(n@np.array([0.35,-0.45,0.82]))),edgecolor='none'))
    lo,hi=V.min(0),V.max(0)
    for a,l,u in zip('xyz',lo,hi): getattr(ax,'set_%slim'%a)(l,u)
    ax.set_box_aspect(np.maximum(hi-lo,1)); ax.view_init(elev=40,azim=-50); ax.set_axis_off()
    ax.set_title('3D (%s of %d triangles)'%(len(sel),len(tris)))
    plt.suptitle(title); plt.savefig(png,dpi=75,bbox_inches='tight')
    print('bounds',lo.round(),hi.round())
if __name__=='__main__': render(*sys.argv[1:4])
