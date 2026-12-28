import numpy as np, trimesh, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from gnm_fit5 import B, BD, F, NP, SK, V0, g, names, skeleton_measures, soft_measures
from gnm_paths import output_dir

OUT = output_dir("samples")

pn = [names[SK[i]] for i in range(len(SK))] + [names[BD[i]] for i in range(len(BD))]
pos = {n: i for i, n in enumerate(pn)}
smap = np.asarray(g.skeletal_pca_mapping, np.float32)

rng = np.random.default_rng(7)


def skel_scale(factor):
    """uniform bone-length scaling: z along the main skeletal PCA mode set so height ~ factor."""
    p = np.zeros(NP, np.float32)
    # per-bone axial scale deltas: all bones * (factor-1)
    for i, n in enumerate(pn[:len(SK)]):
        p[i] = factor - 1.0
    return p


def soft(modes):
    p = np.zeros(NP, np.float32)
    for k, v in modes.items():
        p[pos[k]] = v
    return p


def rand_body(seed, s_scale=0.8, b_scale=0.8):
    r = np.random.default_rng(seed)
    p = np.zeros(NP, np.float32)
    p[:len(SK)] = r.normal(0, s_scale, len(SK)) @ smap
    p[len(SK):] = r.normal(0, b_scale, len(BD))
    return np.clip(p, -3, 3)


bodies = {
    "template": np.zeros(NP, np.float32),
    "heavy (+2.0)": soft({"body_000": 2.0}),
    "lean (-2.0)": soft({"body_000": -2.0}),
    "tall (+15cm)": skel_scale(1.09),
    "short (-12cm)": skel_scale(0.93),
    "random #1": rand_body(1),
    "random #2": rand_body(2),
    "random #3": rand_body(3),
}

rows = []
for label, p in bodies.items():
    m = {**skeleton_measures(p), **soft_measures(p)}
    rows.append((label, m, p))
    V = (V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))).astype(np.float32)
    trimesh.Trimesh(vertices=V, faces=F, process=False).export(f"{OUT}/{label.replace(' ', '_').replace('#','no').replace('(','').replace(')','').replace('+','p')}.obj")

print(f"{'body':14s} {'H':>6s} {'chest':>6s} {'waist':>6s} {'hip':>6s} {'thigh':>6s} {'arm':>6s} {'neck':>6s}  max|p|")
for label, m, p in rows:
    print(f"{label:14s} {m['height']*100:6.1f} {m['chest']*100:6.1f} {m['waist']*100:6.1f} {m['hip']*100:6.1f} {m['thigh']*100:6.1f} {m['biceps']*100:6.1f} {m['neck']*100:6.1f}  {np.abs(p).max():.2f}")

def render(ax, V, title):
    tri = V[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([0.3, 0.4, 0.85]); light /= np.linalg.norm(light)
    shade = np.clip(n @ light, 0, 1)
    order = np.argsort(tri[:, :, 2].mean(1))
    cols = np.stack([0.75 * shade[order] + 0.2] * 3, 1)
    ax.add_collection(PolyCollection(tri[order][:, :, :2], facecolors=cols, edgecolors="none"))
    ax.set_xlim(-0.85, 0.85); ax.set_ylim(-0.05, 1.95); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title(title, fontsize=9)

fig, axs = plt.subplots(2, 4, figsize=(11, 6.2), dpi=105)
for ax, (label, m, p) in zip(axs.ravel(), rows):
    V = (V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))).astype(np.float32)
    render(ax, V, f"{label}\nH {m['height']*100:.0f} W {m['waist']*100:.0f} C {m['chest']*100:.0f} cm")
plt.tight_layout()
plt.savefig(OUT / "gnm_body_types.png", bbox_inches="tight")
print("saved", OUT / "gnm_body_types.png")
