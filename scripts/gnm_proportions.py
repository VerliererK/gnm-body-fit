import numpy as np, trimesh, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from gnm.shape import gnm_numpy
from gnm_paths import output_dir

OUT = output_dir("samples")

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
skin = np.asarray(g.vertex_group_mask("skin"))
chin = np.asarray(g.vertex_group_mask("chin_region"))
ip = {n: i for i, n in enumerate(PNAMES)}


def meas(p):
    V = V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))
    jp = J @ V
    H = float(V[:, 1].max() - V[:, 1].min())
    hh = float(V[skin][:, 1].max() - V[chin][:, 1].min())
    return dict(height=H, head=hh, ratio=H / hh,
                thigh=float(np.linalg.norm(jp[jidx["left_knee"]] - jp[jidx["left_leg"]])),
                shin=float(np.linalg.norm(jp[jidx["left_foot"]] - jp[jidx["left_knee"]])),
                torso=float(np.linalg.norm(jp[jidx["neck"]] - jp[jidx["hips"]]))), V


BODY_BONES = ["skel_spine_1", "skel_spine_2", "skel_spine_3",
              "skel_left_leg", "skel_right_leg", "skel_left_knee", "skel_right_knee",
              "skel_left_foot", "skel_right_foot"]


def body_scale(f):
    p = np.zeros(len(IDX), np.float32)
    for b in BODY_BONES:
        p[ip[b]] = f
    return p


def solve_ratio(target, bones=BODY_BONES, head=None):
    """find uniform scale f on given bones so that height/head == target"""
    lo, hi = -0.5, 0.5
    for _ in range(40):
        mid = (lo + hi) / 2
        p = np.zeros(len(IDX), np.float32)
        for b in bones:
            p[ip[b]] = mid
        if head:
            for b, v in head.items():
                p[ip[b]] = v
        m, _ = meas(p)
        if m["ratio"] < target:
            lo = mid
        else:
            hi = mid
    return p


def setp(**kw):
    p = np.zeros(len(IDX), np.float32)
    for k, v in kw.items():
        p[ip[k]] = v
    return p


cases = {
    "template": np.zeros(len(IDX), np.float32),
    "8-head (long legs)": solve_ratio(8.0),
    "7-head (short body)": solve_ratio(7.0),
    "7-head (bigger head)": setp(skel_head=0.22, skel_neck=0.10),
    "long thigh / short shin": setp(skel_left_knee=0.18, skel_right_knee=0.18,
                                    skel_left_foot=-0.13, skel_right_foot=-0.13),
    "short thigh / long shin": setp(skel_left_knee=-0.13, skel_right_knee=-0.13,
                                    skel_left_foot=0.18, skel_right_foot=0.18),
}
print(f"{'case':26s} {'H cm':>6s} {'head':>6s} {'ratio':>6s} {'thigh':>6s} {'shin':>6s} {'thigh/shin':>10s} {'max|p|':>6s}")
Vs = {}
for label, p in cases.items():
    m, V = meas(p)
    Vs[label] = V
    print(f"{label:26s} {m['height']*100:6.1f} {m['head']*100:6.1f} {m['ratio']:6.2f} {m['thigh']*100:6.1f} {m['shin']*100:6.1f} {m['thigh']/m['shin']:10.2f} {np.abs(p).max():6.2f}")
    trimesh.Trimesh(vertices=V, faces=F, process=False).export(OUT / ("prop_" + label.split(" (")[0].replace(" ", "_").replace("/", "_") + ".obj"))


def render(ax, V, title):
    tri = V[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([0.3, 0.4, 0.85]); light /= np.linalg.norm(light)
    shade = np.clip(n @ light, 0, 1)
    order = np.argsort(tri[:, :, 2].mean(1))
    cols = np.stack([0.75 * shade[order] + 0.2] * 3, 1)
    ax.add_collection(PolyCollection(tri[order][:, :, :2], facecolors=cols, edgecolors="none"))
    ax.set_xlim(-0.8, 0.8); ax.set_ylim(-0.05, 1.95); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title(title, fontsize=8)

fig, axs = plt.subplots(2, 3, figsize=(9.5, 6.4), dpi=110)
for ax, (label, V) in zip(axs.ravel(), Vs.items()):
    m, _ = meas(cases[label])
    render(ax, V, f"{label}\nH {m['height']*100:.0f}cm  head {m['head']*100:.1f}cm  {m['ratio']:.2f} heads\nthigh {m['thigh']*100:.0f} / shin {m['shin']*100:.0f} cm")
plt.tight_layout()
plt.savefig(OUT / "gnm_proportions.png", bbox_inches="tight")
print("saved", OUT / "gnm_proportions.png")
