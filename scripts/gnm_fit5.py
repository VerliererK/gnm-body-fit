import numpy as np, time, trimesh
from gnm.shape import gnm_numpy
from gnm_paths import output_dir


g = gnm_numpy.GNM.from_remote(version=gnm_numpy.GNMMajorVersion.V4, variant=gnm_numpy.GNMVariant.BODY)
F = np.asarray(g.triangles)
J = np.asarray(g.joint_regressor)
names = list(g.identity_names)
JN = list(g.joint_names)
jidx = {n: i for i, n in enumerate(JN)}
SK = np.array([i for i, n in enumerate(names) if n.startswith("skel_")])
BD = np.array([i for i, n in enumerate(names) if n.startswith("body_")])
zid = np.zeros(g.identity_dim, np.float32)
V0 = np.asarray(g.vertex_positions_bind_pose(identity=zid, expression=np.zeros(g.expression_dim, np.float32))).astype(np.float32)
B_all = np.asarray(g.vertex_identity_basis, np.float32)
B = np.ascontiguousarray(B_all[np.concatenate([SK, BD])])
NP = len(SK) + len(BD)   # 161: [0:61] skel, [61:] body


def loops(V, h):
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


def torso(V, h):
    ls = [L for c, L in loops(V, h) if abs(c[0]) < 0.09]
    return float(max(ls)) if ls else np.nan


def skeleton_measures(p):
    V = V0 + np.tensordot(p[:len(SK)].astype(np.float32), B[:len(SK)], axes=(0, 0))
    jp = J @ V
    H = float(V[:, 1].max() - V[:, 1].min())
    return {
        "height": H,
        "arm_len": float(np.linalg.norm(jp[jidx["left_elbow"]] - jp[jidx["left_arm"]])),
        "forearm_len": float(np.linalg.norm(jp[jidx["left_hand"]] - jp[jidx["left_elbow"]])),
        "thigh_len": float(np.linalg.norm(jp[jidx["left_knee"]] - jp[jidx["left_leg"]])),
        "shin_len": float(np.linalg.norm(jp[jidx["left_foot"]] - jp[jidx["left_knee"]])),
        "torso_len": float(np.linalg.norm(jp[jidx["neck"]] - jp[jidx["hips"]])),
    }


def soft_measures(p):
    """p: full 161 vector; circumferences at joint-relative heights (skeleton part already set)."""
    V = V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))
    jp = J @ V
    ys = jp[jidx["left_arm"], 1]; ye = jp[jidx["left_elbow"], 1]
    yh = jp[jidx["hips"], 1]; yk = jp[jidx["left_knee"], 1]
    yn = jp[jidx["neck"], 1]; yhd = jp[jidx["head"], 1]
    H = float(V[:, 1].max() - V[:, 1].min())
    out = {}
    out["chest"] = torso(V, ys - 0.13)
    out["waist"] = torso(V, 0.615 * H)
    out["hip"] = torso(V, 0.545 * H)
    out["neck"] = torso(V, yn + 0.5 * (yhd - yn))
    ls = [L for c, L in loops(V, yk + 0.60 * (yh - yk)) if 0.02 < c[0] < 0.35]
    out["thigh"] = float(np.mean(ls)) if ls else np.nan
    ls = [L for c, L in loops(V, 0.5 * (ys + ye)) if 0.15 < abs(c[0]) < 0.5]
    out["biceps"] = float(np.mean(ls)) if ls else np.nan
    return out


def lm_fit(fun, target, p0, free_idx, prior_w=0.02, iters=8, eps=0.05, tol=0.003, verbose=True):
    p = p0.copy(); keys = list(target); t = np.array([target[k] for k in keys]); t0 = time.time()
    lam = 1e-3
    def res(p):
        m = fun(p); return np.array([m[k] for k in keys])
    r0 = res(p)
    cost = lambda r, p: 0.5 * (((r - t) / tol) ** 2).sum() + 0.5 * prior_w ** 2 * (p @ p)
    c = cost(r0, p)
    n = len(free_idx)
    for it in range(iters):
        Jac = np.empty((len(keys), n))
        for k, j in enumerate(free_idx):
            pp = p.copy(); pp[j] += eps
            Jac[:, k] = (res(pp) - r0) / eps / tol
        rf = np.concatenate([(r0 - t) / tol, prior_w * p])
        Jf = np.vstack([Jac, prior_w * np.eye(NP)[free_idx].T])
        A = Jf.T @ Jf + lam * np.eye(n)
        dp = np.linalg.solve(A, -Jf.T @ rf)
        if np.linalg.norm(dp) > 1.0:
            dp *= 1.0 / np.linalg.norm(dp)
        pn = p.copy(); pn[free_idx] = np.clip(p[free_idx] + dp, -3, 3)
        rn = res(pn); cn = cost(rn, pn)
        if not np.all(np.isfinite(rn)) or cn >= c:
            lam *= 10
            if verbose: print(f"  it{it}: reject lam->{lam:.0e}")
            if lam > 1e6: break
            continue
        p, r0, c = pn, rn, cn; lam = max(lam / 3, 1e-6)
        if verbose:
            print(f"  it{it}: max|err|={np.abs(rn-t).max()*1000:.1f} mm cost={c:.2f} max|p|={np.abs(p).max():.2f}")
        if np.abs(rn - t).max() < 0.0003: break
    if verbose: print(f"  total {time.time()-t0:.1f}s")
    return p


if __name__ == "__main__":
    OUT = output_dir("fit")
    print("template skeleton (cm):", {k: round(v*100,1) for k,v in skeleton_measures(np.zeros(NP)).items()})
    print("template soft (cm):", {k: round(v*100,1) for k,v in soft_measures(np.zeros(NP)).items()})

    # person: 178 cm, tape values in cm
    sc = 1.78 / 1.708
    t0m = skeleton_measures(np.zeros(NP))
    sk_target = {"height": 1.78, **{k: t0m[k] * sc for k in ("arm_len", "forearm_len", "thigh_len", "shin_len", "torso_len")}}
    sf_target = {"chest": 1.00, "waist": 0.84, "hip": 0.98, "neck": 0.38, "thigh": 0.58, "biceps": 0.34}

    print("\n=== stage 1: skeleton")
    p = lm_fit(skeleton_measures, sk_target, np.zeros(NP), list(SK))
    m = skeleton_measures(p)
    for k in sk_target: print(f"   {k:12s} target {sk_target[k]*100:6.1f} got {m[k]*100:6.1f} err {(m[k]-sk_target[k])*100:+.2f} cm")

    print("\n=== stage 2: soft tissue")
    p = lm_fit(soft_measures, sf_target, p, list(range(len(SK), NP)))
    m = soft_measures(p)
    for k in sf_target: print(f"   {k:8s} target {sf_target[k]*100:6.1f} got {m[k]*100:6.1f} err {(m[k]-sf_target[k])*100:+.2f} cm")

    ms = skeleton_measures(p)
    print("   skeleton after stage2:", {k: round(v*100,1) for k,v in ms.items()})
    pn = [names[SK[i]] for i in range(len(SK))] + [names[BD[i]] for i in range(len(BD))]
    top = np.argsort(-np.abs(p))[:8]
    print("   biggest params:", [(pn[i], round(float(p[i]), 2)) for i in top])
    print("   ||p|| =", round(float(np.linalg.norm(p)), 2))
    np.save(OUT / "gnm_fit_p.npy", p)
    V = (V0 + np.tensordot(p.astype(np.float32), B, axes=(0, 0))).astype(np.float32)
    trimesh.Trimesh(vertices=V, faces=F, process=False).export(OUT / "gnm_body_fitted.obj")
    print("   wrote", OUT / "gnm_body_fitted.obj", "bbox:", np.round(V.min(0),3), np.round(V.max(0),3))
