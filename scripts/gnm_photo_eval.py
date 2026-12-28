"""身高+體重+正面/側面剪影 -> 擬合 GNM Body，與合成 ground truth 比較誤差。"""
import numpy as np, trimesh, json, time
import matplotlib
matplotlib.use("Agg")
from scipy.spatial import cKDTree
from scipy import ndimage
from gnm_silhouette import (g, F, B, V0, N, IDX, PNAMES, SK, BD, J, JIDX,
                            render_mask, mask_boundary_points, build_outline_edge_set,
                            outline_points, IMG_W, IMG_H, project, SKIN)
from gnm_paths import output_dir

OUT = output_dir("evaluation")

SMAP = np.asarray(g.skeletal_pca_mapping, np.float32)
PX2MM = CAM_D_PX = 4000.0 / 1600.0     # 1 px ≈ 2.5 mm at 4 m
IP = {n: i for i, n in enumerate(PNAMES)}


# ---------- 量測 ----------
def _loops(V, h):
    m = trimesh.Trimesh(vertices=V, faces=F, process=False)
    sec = m.section(plane_origin=[0, h, 0], plane_normal=[0, 1, 0])
    if sec is None:
        return []
    out = []
    for d in sec.discrete:
        d = np.asarray(d)
        if len(d) < 4:
            continue
        L = np.linalg.norm(np.diff(np.vstack([d, d[:1]]), axis=0), axis=1).sum()
        out.append((d.mean(axis=0), L))
    return out


def _torso(V, h):
    ls = [L for c, L in _loops(V, h) if abs(c[0]) < 0.09]
    return float(max(ls)) if ls else np.nan


def measure_V(V):
    jp = J @ V
    ys, ye = jp[JIDX["left_arm"], 1], jp[JIDX["left_elbow"], 1]
    yh, yk = jp[JIDX["hips"], 1], jp[JIDX["left_knee"], 1]
    yn, yhd = jp[JIDX["neck"], 1], jp[JIDX["head"], 1]
    H = float(V[:, 1].max() - V[:, 1].min())
    out = dict(height=H)
    out["chest"] = _torso(V, ys - 0.13)
    out["waist"] = _torso(V, 0.615 * H)
    out["hip"] = _torso(V, 0.545 * H)
    out["neck"] = _torso(V, yn + 0.5 * (yhd - yn))
    ls = [L for c, L in _loops(V, yk + 0.60 * (yh - yk)) if 0.02 < c[0] < 0.35]
    out["thigh"] = float(np.mean(ls)) if ls else np.nan
    ls = [L for c, L in _loops(V, 0.5 * (ys + ye)) if 0.15 < abs(c[0]) < 0.5]
    out["biceps"] = float(np.mean(ls)) if ls else np.nan
    return out


def volume(V):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return abs(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


# ---------- ground truth ----------
def make_gt(seed=0, pert_amp=0.004):
    rng = np.random.default_rng(seed)
    p = np.zeros(N, np.float32)
    p[:len(SK)] = rng.normal(0, 0.8, len(SK)).astype(np.float32) @ SMAP
    p[len(SK):] = rng.normal(0, 0.8, len(BD)).astype(np.float32)
    p = np.clip(p, -3, 3)
    V = (V0 + np.tensordot(p, B, axes=(0, 0))).astype(np.float64)
    nrm = trimesh.Trimesh(vertices=V, faces=F, process=False).vertex_normals
    K = 30
    ctr = V[rng.choice(len(V), K, replace=False)]
    rad = rng.uniform(0.10, 0.22, K)
    amp = rng.normal(0, pert_amp, K)
    d = np.zeros(len(V))
    for c, r, a in zip(ctr, rad, amp):
        w = np.exp(-((V - c) ** 2).sum(1) / (2 * r * r))
        d += a * w / (w.max() + 1e-9)
    V_gt = V + nrm * d[:, None]
    return p, V_gt.astype(np.float32), d


# ---------- 擬合 ----------
def _sd_field(mask):
    """signed distance field (px): >0 outside, <0 inside"""
    return ndimage.distance_transform_edt(~mask) - ndimage.distance_transform_edt(mask)


def _sample(field, uv):
    h, w = field.shape
    x = np.clip(uv[:, 0], 0, w - 1.001); y = np.clip(uv[:, 1], 0, h - 1.001)
    x0 = np.floor(x).astype(int); y0 = np.floor(y).astype(int)
    fx = x - x0; fy = y - y0
    return (field[y0, x0] * (1 - fx) * (1 - fy) + field[y0, x0 + 1] * fx * (1 - fy)
            + field[y0 + 1, x0] * (1 - fx) * fy + field[y0 + 1, x0 + 1] * fx * fy)


class Fitter:
    def __init__(self, views, masks, height, weight, prior_w=0.15, rho_fit=1000.0):
        self.views = views
        self.sd = {v: _sd_field(masks[v]) for v in views}
        self.edges = {v: build_outline_edge_set(v) for v in views}
        self.h_t, self.w_t, self.prior_w, self.rho = height, weight, prior_w, rho_fit

    def V(self, p):
        return (V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))).astype(np.float32)

    def sim(self, uv, i, sim_params):
        s, tx, ty = sim_params[3 * i: 3 * i + 3]
        c = np.array([IMG_W / 2, IMG_H / 2])
        return c + s * (uv - c) + np.array([tx, ty])

    def residual(self, x):
        p = x[:N]; sp = x[N:]
        V = self.V(p)
        res = []
        for i, v in enumerate(self.views):
            uv = self.sim(outline_points(V, v, self.edges[v]), i, sp)
            s = _sample(self.sd[v], uv) * PX2MM      # signed distance, mm
            res.append(s / 3.0 / np.sqrt(len(s)))    # 逐點殘差，整體 = RMS/3mm
        m = measure_V(V)
        scalars = np.array([(m["height"] - self.h_t) / 0.003,
                            (volume(V) * self.rho - self.w_t) / 0.5])
        return np.concatenate(res + [scalars, self.prior_w * p])

    def init_from_height_weight(self):
        """先用身高(全骨等比例) + 體重(body_000) 起始"""
        p = np.zeros(N, np.float32)
        bones = [IP[b] for b in ("skel_spine_1", "skel_spine_2", "skel_spine_3",
                                 "skel_left_leg", "skel_right_leg", "skel_left_knee",
                                 "skel_right_knee", "skel_left_foot", "skel_right_foot")]
        for _ in range(12):
            V = self.V(p); H = V[:, 1].max() - V[:, 1].min()
            e_h = self.h_t - H
            # dH/dscale
            p2 = p.copy(); p2[bones] += 0.01
            H2 = self.V(p2)[:, 1].max() - self.V(p2)[:, 1].min()
            dh = (H2 - H) / 0.01
            p[bones] += np.clip(e_h / dh, -0.05, 0.05)
            V = self.V(p)
            e_w = self.w_t - volume(V) * self.rho
            p2 = p.copy(); p2[IP["body_000"]] += 0.02
            dw = (volume(self.V(p2)) * self.rho - volume(V) * self.rho) / 0.02
            p[IP["body_000"]] += np.clip(e_w / dw, -0.2, 0.2)
            if abs(e_h) < 1e-4 and abs(e_w) < 0.05:
                break
        p = np.clip(p, -3, 3)
        return p

    def fit(self, iters=10, verbose=True):
        x = np.zeros(N + 3 * len(self.views))
        x[:N] = self.init_from_height_weight()
        x[N + 0::3] = 1.0
        lam = 1e-2
        t0 = time.time()
        r = self.residual(x); c = float(r @ r)
        if verbose:
            print(f"  init: cost={c:.1f} height_err={(measure_V(self.V(x[:N]))['height']-self.h_t)*100:+.2f}cm")
        for it in range(iters):
            Jm = np.empty((len(r), len(x)))
            for k in range(len(x)):
                h = 0.02 if k < N else 0.5
                xp = x.copy(); xp[k] += h
                Jm[:, k] = (self.residual(xp) - r) / h
            dx = np.linalg.solve(Jm.T @ Jm + lam * np.eye(len(x)), -Jm.T @ r)
            # backtracking line search
            alpha, ok = 1.0, False
            for _ in range(8):
                xn = x.copy()
                xn[:N] = np.clip(x[:N] + alpha * dx[:N], -3, 3)
                xn[N:] = x[N:] + alpha * dx[N:]
                rn = self.residual(xn); cn = float(rn @ rn)
                if cn < c:
                    ok = True
                    break
                alpha *= 0.5
            if ok:
                x, r, c = xn, rn, cn; lam = max(lam / 3, 1e-6)
                if verbose:
                    print(f"  it{it}: alpha={alpha:.2g} cost={c:.2f} |dx|={np.abs(dx).max():.2f}  {time.time()-t0:.1f}s")
                if np.abs(alpha * dx).max() < 2e-3:
                    break
            else:
                lam *= 10
                if verbose:
                    print(f"  it{it}: reject lam->{lam:.0e}")
                if lam > 1e5:
                    break
        return x


if __name__ == "__main__":
    KEYS = ["chest", "waist", "hip", "thigh", "biceps", "neck"]
    out = {}
    keep = {}
    for seed in (0, 1, 2):
        p_gt, V_gt, dpert = make_gt(seed)
        m_gt = measure_V(V_gt)
        w_gt = volume(V_gt) * 1020.0
        print(f"\n=== GT seed {seed}: H {m_gt['height']*100:.1f} cm, W {w_gt:.1f} kg, "
              f"C {m_gt['chest']*100:.1f} W {m_gt['waist']*100:.1f} H {m_gt['hip']*100:.1f} cm")
        masks = {"front": render_mask(V_gt, "front"), "side": render_mask(V_gt, "side")}
        res_gt = {}
        for cond, views in (("front", ["front"]), ("front+side", ["front", "side"])):
            print(f"--- 條件: {cond}")
            f = Fitter(views, masks, m_gt["height"], w_gt)
            x = f.fit(iters=5)
            V_fit = f.V(x[:N])
            if seed == 0:
                keep[cond] = (V_fit.copy(), masks, x.copy())
            m_fit = measure_V(V_fit)
            w_fit = volume(V_fit) * 1020.0
            rms = float(np.sqrt(((V_fit - V_gt) ** 2).sum(1).mean()) * 100)
            res_gt[cond] = dict(
                height_err=float((m_fit["height"] - m_gt["height"]) * 100),
                weight_err=float(w_fit - w_gt),
                meas_err={k: float((m_fit[k] - m_gt[k]) * 100) for k in KEYS},
                surface_rms=rms,
                param_norm=float(np.linalg.norm(x[:N])),
                sim=x[N:].tolist(),
                p=x[:N].tolist(),
            )
            print("   height err %.2f cm | weight err %+.2f kg | surface RMS %.2f cm | ||p|| %.2f" % (
                res_gt[cond]["height_err"], res_gt[cond]["weight_err"], rms, res_gt[cond]["param_norm"]))
            print("   circumf err (cm): " + ", ".join(f"{k} {v:+.2f}" for k, v in res_gt[cond]["meas_err"].items()))
        out[seed] = res_gt
    with (OUT / "gnm_photo_eval.json").open("w") as report:
        json.dump(out, report, indent=1)
    print("\nsaved", OUT / "gnm_photo_eval.json")

    # 視覺化 seed 0：GT 剪影邊界(紅) + 擬合輪廓(藍)
    import matplotlib.pyplot as plt
    from scipy import ndimage as ndi
    fig, axs = plt.subplots(2, 2, figsize=(8, 11), dpi=100)
    V_gt0 = None
    for r, cond in enumerate(("front", "front+side")):
        V_fit, masks, x = keep[cond]
        for c, view in enumerate(("front", "side")):
            ax = axs[r, c]
            m = masks[view]
            b = m & ~ndi.binary_erosion(m)
            ys, xs = np.nonzero(b)
            ax.scatter(xs, ys, s=1, c="r", label="GT silhouette")
            uv = outline_points(V_fit, view, build_outline_edge_set(view))
            if view in cond.split("+"):
                i = ["front", "side"].index(view)
                s, tx, ty = x[N + 3 * i: N + 3 * i + 3]
            else:
                s, tx, ty = 1.0, 0.0, 0.0
            cc = np.array([IMG_W / 2, IMG_H / 2])
            uv = cc + s * (uv - cc) + np.array([tx, ty])
            ax.scatter(uv[:, 0], uv[:, 1], s=1, c="b", label="fitted outline")
            ax.set_xlim(0, IMG_W); ax.set_ylim(IMG_H, 0); ax.set_aspect("equal"); ax.axis("off")
            ax.set_title(f"{cond} / {view} view", fontsize=9)
    plt.tight_layout(); plt.savefig(OUT / "gnm_photo_eval_overlay.png", bbox_inches="tight")
    print("saved", OUT / "gnm_photo_eval_overlay.png")
