import numpy as np
from gnm.shape import gnm_numpy

g = gnm_numpy.GNM.from_remote(version=gnm_numpy.GNMMajorVersion.V4, variant=gnm_numpy.GNMVariant.BODY)
names = list(g.identity_names)
IDX = np.array([i for i, n in enumerate(names) if n.startswith("skel_") or n.startswith("body_")])
PNAMES = [names[i] for i in IDX]
B = np.ascontiguousarray(np.asarray(g.vertex_identity_basis, np.float32)[IDX])
V0 = np.asarray(g.vertex_positions_bind_pose(identity=np.zeros(g.identity_dim, np.float32),
                                            expression=np.zeros(g.expression_dim, np.float32))).astype(np.float32)
for grp in ("head", "chin_region", "skin", "forehead_region"):
    m = np.asarray(g.vertex_group_mask(grp))
    v = V0[m]
    print(f"{grp:16s} n={m.sum():6d} y {v[:,1].min():.3f}..{v[:,1].max():.3f}  x {v[:,0].min():+.3f}..{v[:,0].max():+.3f}")

# 用「頭頂 - 下巴底」當頭高
chin = np.asarray(g.vertex_group_mask("chin_region"))
skin = np.asarray(g.vertex_group_mask("skin"))
# 下巴最低點：chin_region 的 y 最小值；頭頂：skin 的 y 最大值
def head_dims(V):
    top = V[skin][:, 1].max()
    chin_y = V[chin][:, 1].min()
    return top - chin_y, top

hh, top = head_dims(V0)
H = V0[:, 1].max() - V0[:, 1].min()
print(f"\ntemplate: height {H:.3f}  head(top-chin) {hh:.3f}  ratio {H/hh:.2f}  (top {top:.3f})")

# 掃 face(100) 模式 ±2σ，看哪些會改頭高/頭寬
face_idx = [i for i, n in enumerate(PNAMES) if n.startswith("face_")]
print("\n--- face 模式 ±2σ 對頭高/頭寬的影響（只列 |Δ|>2mm 的）")
res = []
for k in face_idx:
    j = PNAMES.index(k)
    for s in (2.0, -2.0):
        p = np.zeros(len(IDX), np.float32); p[j] = s
        V = V0 + np.tensordot(p, B, axes=(0, 0))
        h2, _ = head_dims(V)
        w0 = V0[skin][:, 0].max() - V0[skin][:, 0].min()
        w2 = V[skin][:, 0].max() - V[skin][:, 0].min()
        res.append((k, s, (h2 - hh) * 100, (w2 - w0) * 100))
for k, s, dh, dw in res:
    if abs(dh) > 0.2 or abs(dw) > 0.2:
        print(f"  {k} {s:+.0f}s: dHeadH {dh:+.1f} mm  dHeadW {dw:+.1f} mm")
