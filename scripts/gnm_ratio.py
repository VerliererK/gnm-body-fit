import numpy as np, trimesh
from gnm.shape import gnm_numpy

g = gnm_numpy.GNM.from_remote(version=gnm_numpy.GNMMajorVersion.V4, variant=gnm_numpy.GNMVariant.BODY)
F = np.asarray(g.triangles)
J = np.asarray(g.joint_regressor)
names = list(g.identity_names)
jn = list(g.joint_names)
jidx = {n: i for i, n in enumerate(jn)}
IDX = np.array([i for i, n in enumerate(names) if n.startswith("skel_") or n.startswith("body_")])
PNAMES = [names[i] for i in IDX]
B = np.ascontiguousarray(np.asarray(g.vertex_identity_basis, np.float32)[IDX])
V0 = np.asarray(g.vertex_positions_bind_pose(identity=np.zeros(g.identity_dim, np.float32),
                                            expression=np.zeros(g.expression_dim, np.float32))).astype(np.float32)
head_mask = np.asarray(g.vertex_group_mask("head"))
print("head group verts:", head_mask.sum())


def meas(p):
    V = V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))
    jp = J @ V
    H = float(V[:, 1].max() - V[:, 1].min())
    hv = V[head_mask]
    head_h = float(hv[:, 1].max() - hv[:, 1].min())
    head_w = float(hv[:, 0].max() - hv[:, 0].min())
    return {
        "height": H, "head_h": head_h, "head_w": head_w, "ratio": H / head_h,
        "thigh": float(np.linalg.norm(jp[jidx["left_knee"]] - jp[jidx["left_leg"]])),
        "shin": float(np.linalg.norm(jp[jidx["left_foot"]] - jp[jidx["left_knee"]])),
        "torso": float(np.linalg.norm(jp[jidx["neck"]] - jp[jidx["hips"]])),
        "arm": float(np.linalg.norm(jp[jidx["left_elbow"]] - jp[jidx["left_arm"]])),
    }


def P(**kw):
    p = np.zeros(len(IDX), np.float32)
    for k, v in kw.items():
        p[PNAMES.index(k)] = v
    return p

base = meas(np.zeros(len(IDX)))
print("template:", {k: round(v, 3) for k, v in base.items()}, "頭身比", round(base["ratio"], 2))

print("\n--- 每個 skel 參數 +0.15 的影響（Δ cm / Δ 比例）")
for k in ["skel_head", "skel_neck", "skel_spine_1", "skel_spine_2", "skel_spine_3",
          "skel_left_leg", "skel_left_knee", "skel_left_foot", "skel_left_arm", "skel_left_elbow"]:
    m = meas(P(**{k: 0.15}))
    print(f"{k:16s} H {100*(m['height']-base['height']):+5.1f}  head_h {100*(m['head_h']-base['head_h']):+5.1f}  "
          f"head_w {100*(m['head_w']-base['head_w']):+5.1f}  ratio {m['ratio']-base['ratio']:+.2f}  "
          f"thigh {100*(m['thigh']-base['thigh']):+5.1f}  shin {100*(m['shin']-base['shin']):+5.1f}  torso {100*(m['torso']-base['torso']):+5.1f}")
