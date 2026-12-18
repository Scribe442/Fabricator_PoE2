"""Render a binary STL from the game camera, from behind and from above.
Usage: python tools/render_stl.py IN.stl OUT.png "title"
"""
import sys, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
def load(p):
    d=open(p,'rb').read(); n=int.from_bytes(d[80:84],'little')
    r=np.frombuffer(d[84:84+50*n],dtype=[('n','<f4',3),('v','<f4',(3,3)),('a','<u2')]); return r['v'].astype(np.float64)
def view(ax,T,az,el,title):
    a,e=np.radians(az),np.radians(el)
    cam=np.array([np.cos(e)*np.cos(a),np.cos(e)*np.sin(a),np.sin(e)])
    right=np.array([-np.sin(a),np.cos(a),0]); up=np.cross(cam,right)
    n=np.cross(T[:,1]-T[:,0],T[:,2]-T[:,0]); n/=np.linalg.norm(n,axis=1,keepdims=True)+1e-12
    vis=n@cam>0; T=T[vis]; n=n[vis]
    depth=(T.mean(1)@cam); o=np.argsort(depth)
    P=np.stack([T@right,T@up],-1)[o]
    light=np.array([0.3,-0.5,0.8]); light/=np.linalg.norm(light)
    sh=0.25+0.7*np.clip(n[o]@light,0,1)
    ax.add_collection(PolyCollection(P,facecolors=plt.cm.gray(sh),edgecolor='none'))
    ax.set_xlim(P[:,:,0].min(),P[:,:,0].max()); ax.set_ylim(P[:,:,1].min(),P[:,:,1].max()); ax.set_aspect('equal'); ax.axis('off'); ax.set_title(title)
def main():
    T=load(sys.argv[1]); fig,axs=plt.subplots(1,3,figsize=(24,9))
    view(axs[0],T,225,50,'from the assumed game camera (az 225, el 50)')
    view(axs[1],T,45,35,'from behind (az 45, el 35): hidden backs')
    view(axs[2],T,270,89.5,'straight down')
    dims=T.reshape(-1,3).max(0)-T.reshape(-1,3).min(0)
    plt.suptitle(sys.argv[3]+'  |  %.0f x %.0f x %.0f mm, %d triangles'%(*dims,len(T)))
    plt.savefig(sys.argv[2],dpi=70,bbox_inches='tight')

if __name__=='__main__':
    main()
