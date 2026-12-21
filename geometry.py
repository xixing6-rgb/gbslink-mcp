import re
import uuid
import bridge as b
import handoff as h


def audit(model,export=False,union=False):
    import numpy as np
    import trimesh
    root=b.BASE/'models'
    source=root/model
    if (not re.fullmatch(r'[A-Za-z0-9_-]{1,64}\.stl',model) or source.resolve()!=source
        or not source.is_file() or source.stat().st_size>12_000_000):
        raise ValueError('仅允许 models 内 12 MB 以内的英文名称 STL')
    mesh=trimesh.load(source,file_type='stl',force='mesh')
    if not 4<=len(mesh.faces)<=60000 or not np.isfinite(mesh.vertices).all():
        raise ValueError('仅允许 4–60000 个有效三角面')
    low,high=mesh.bounds
    fits=bool(np.all(low>=[-15,-15,-4]) and np.all(high<=[15,15,6]) and high[2]>=1)
    parts=mesh.split(only_watertight=False)
    ok=bool(mesh.is_volume and all(part.is_volume for part in parts))
    bounds=np.array([part.bounds for part in parts])
    overlap=None
    if len(parts)<=512:
        shared=np.minimum(bounds[:,None,1],bounds[None,:,1])-np.maximum(bounds[:,None,0],bounds[None,:,0])
        overlap=int(np.triu((shared>1e-6).all(axis=2),1).sum())
    info=dict(model=model,units='m (假设)',sha256=h.digest(source),bounds=mesh.bounds.tolist(),
              triangles=len(mesh.faces),closed=ok,parts=len(parts),possible_overlap_pairs=overlap,
              fits_domain=fits,eligible=ok and fits,native_verified=False,
              note='包围盒交叠只提示风险。仍需复核几何相交、比例和朝向。DXF 为米制 3DFACE 参考几何。')
    if union:
        if not ok or len(parts)>512:raise ValueError('仅支持 512 个以内的封闭实体')
        merged=trimesh.boolean.union(parts,engine='manifold')
        if not merged.is_volume or len(merged.faces)>60000:raise ValueError('并集未通过检查')
        filename='merged_'+uuid.uuid4().hex+'.stl'
        merged.export(root/filename)
        info.update(merged=audit(filename),volume_before=float(mesh.volume),volume_after=float(merged.volume))
    if export:
        import ezdxf
        d=b.BASE/'exports'/uuid.uuid4().hex
        d.mkdir(parents=True)
        path=d/'reference.dxf'
        doc=ezdxf.new('R2010')
        doc.units=6
        space=doc.modelspace()
        for face in mesh.triangles:space.add_3dface(face.tolist())
        doc.saveas(path)
        if len(ezdxf.readfile(path).modelspace())!=len(mesh.faces):raise ValueError('DXF 面数不一致')
        info['dxf']=str(path)
        b.save(d/'audit.json',info)
    return info
