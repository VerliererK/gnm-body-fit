"""GNM Body 剪影工具：虛擬相機投影、遮罩渲染、輪廓點抽取、chamfer 距離。"""
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from scipy import ndimage
from scipy.spatial import cKDTree
from gnm.shape import gnm_numpy

g = gnm_numpy.GNM.from_remote(version=gnm_numpy.GNMMajorVersion.V4, variant=gnm_numpy.GNMVariant.BODY)
F = np.asarray(g.triangles)
names = list(g.identity_names)
SK = np.array([i for i, n in enumerate(names) if n.startswith("skel_")])
BD = np.array([i for i, n in enumerate(names) if n.startswith("body_")])
IDX = np.concatenate([SK, BD])
PNAMES = [names[i] for i in IDX]
B = np.ascontiguousarray(np.asarray(g.vertex_identity_basis, np.float32)[IDX])
V0 = np.asarray(g.vertex_positions_bind_pose(identity=np.zeros(g.identity_dim, np.float32),
                                            expression=np.zeros(g.expression_dim, np.float32))).astype(np.float32)
N = len(IDX)
J = np.asarray(g.joint_regressor)
JN = list(g.joint_names)
JIDX = {n: i for i, n in enumerate(JN)}
SKIN = np.asarray(g.vertex_group_mask("skin"))
SKIN_FACE = SKIN[F].all(1)

# 內部邊（一面前向一面背向）與其相鄰面
_e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
_ef = np.tile(np.arange(len(F)), 3)
_key = np.sort(_e, axis=1)
_o = np.lexsort((_key[:, 1], _key[:, 0]))
_k, _es, _fs = _key[_o], _e[_o], _ef[_o]
_same = np.all(_k[1:] == _k[:-1], axis=1)
EDGE_PAIRS = np.stack([_es[:-1][_same], _es[1:][_same]], 0)     # (2, E, 2)
FACE_PAIRS = np.stack([_fs[:-1][_same], _fs[1:][_same]], 0)     # (2, E)

IMG_H, IMG_W = 768, 512
CAM_D, FOCAL, Y_CENTER = 4.0, 1600.0, 0.86


def project(V, view):
    if view == "front":
        lat, depth = V[:, 0], CAM_D - V[:, 2]
    elif view == "side":
        lat, depth = V[:, 2], CAM_D - V[:, 0]
    elif view == "back":
        lat, depth = -V[:, 0], CAM_D + V[:, 2]
    else:
        raise ValueError(view)
    u = FOCAL * lat / depth + IMG_W / 2
    v = IMG_H / 2 - FOCAL * (V[:, 1] - Y_CENTER) / depth
    return np.stack([u, v], 1)


def render_mask(V, view):
    uv = project(V, view)
    fig = plt.figure(figsize=(IMG_W / 100, IMG_H / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_xlim(0, IMG_W); ax.set_ylim(IMG_H, 0); ax.axis("off")
    ax.add_collection(PolyCollection(uv[F], facecolors="k", edgecolors="k", linewidths=0.3))
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba())
    plt.close(fig)
    return buf[:, :, 0] < 128


def mask_boundary_points(mask, n=1200, seed=0):
    b = mask & ~ndimage.binary_erosion(mask)
    ys, xs = np.nonzero(b)
    rng = np.random.default_rng(seed)
    sel = rng.choice(len(xs), size=min(n, len(xs)), replace=False)
    return np.stack([xs[sel], ys[sel]], 1).astype(np.float64)


_VIEW_DIR = {"front": np.array([0, 0, -1.0]), "back": np.array([0, 0, 1.0]), "side": np.array([-1.0, 0, 0])}


def _outline_edges(V, view):
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    facing = (n @ _VIEW_DIR[view]) > 0
    sel = (facing[FACE_PAIRS[0]] != facing[FACE_PAIRS[1]]) & SKIN_FACE[FACE_PAIRS[0]] & SKIN_FACE[FACE_PAIRS[1]]
    return sel


def build_outline_edge_set(view, tol=4.0):
    """在模板上固定「外輪廓」邊集合：排除口腔/眼窩等內部結構造成的假輪廓。"""
    m = render_mask(V0, view)
    bp = mask_boundary_points(m, n=4000)
    tree = cKDTree(bp)
    sel = _outline_edges(V0, view)
    idx = np.nonzero(sel)[0]
    p = 0.5 * (V0[EDGE_PAIRS[0][idx, 0]] + V0[EDGE_PAIRS[0][idx, 1]])
    uv = project(p, view)
    d, _ = tree.query(uv)
    keep = idx[d < tol]
    return keep


def outline_points(V, view, edge_ids, max_pts=800):
    ep = EDGE_PAIRS[0][edge_ids]
    pts = V[ep.reshape(-1)]
    uv = project(pts, view)
    if len(uv) > max_pts:
        uv = uv[:: max(1, len(uv) // max_pts)]
    return uv
