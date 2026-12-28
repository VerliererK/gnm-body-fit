import numpy as np, trimesh, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from gnm_fit5 import B, F, V0
from gnm_paths import output_dir

OUT = output_dir("fit")

def render(ax, V, F, azim=0.0, title=""):
    # orthographic front/side projection with simple lambert shading + painter's sort
    V = V.copy()
    if azim:
        c, s = np.cos(azim), np.sin(azim)
        R = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
        V = V @ R.T
    tri = V[F]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    light = np.array([0.3, 0.4, 0.85]); light /= np.linalg.norm(light)
    shade = np.clip(n @ light, 0, 1)
    depth = tri[:, :, 2].mean(1)
    order = np.argsort(depth)
    polys = tri[order][:, :, :2]
    cols = np.stack([0.75 * shade[order] + 0.2] * 3, 1)
    pc = PolyCollection(polys, facecolors=cols, edgecolors="none")
    ax.add_collection(pc)
    ax.set_xlim(-0.85, 0.85); ax.set_ylim(-0.05, 1.85); ax.set_aspect("equal")
    ax.axis("off"); ax.set_title(title, fontsize=11)

p = np.load(OUT / "gnm_fit_p.npy")
Vt = V0
Vf = (V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))).astype(np.float32)
fig, axs = plt.subplots(1, 3, figsize=(9, 5.2), dpi=110)
render(axs[0], Vt, F, title="GNM Body template\n170.8 cm")
render(axs[1], Vf, F, title="fitted: 178 / 100 / 84 / 98\n(chest/waist/hip cm)")
render(axs[2], Vf, F, azim=np.pi / 2, title="fitted, side view")
plt.tight_layout()
plt.savefig(OUT / "gnm_fit_compare.png", bbox_inches="tight")
print("saved", OUT / "gnm_fit_compare.png")
