import numpy as np
from gnm_fit5 import BD, NP, SK, g, lm_fit, skeleton_measures, soft_measures

rng = np.random.default_rng(0)
for trial in range(3):
    # random plausible body: correlated skeletal PCA + body soft-tissue modes
    z = rng.normal(0, 1, len(SK)).astype(np.float32) * 0.7
    p_true = np.zeros(NP, np.float32)
    p_true[:len(SK)] = z @ np.asarray(g.skeletal_pca_mapping, np.float32)
    p_true[len(SK):] = rng.normal(0, 0.7, len(BD)).astype(np.float32)
    m_true = {**skeleton_measures(p_true), **soft_measures(p_true)}
    # noisy tape measurements (+-0.5 cm)
    sk_t = {k: m_true[k] + rng.normal(0, 0.005) for k in ("height", "arm_len", "forearm_len", "thigh_len", "shin_len", "torso_len")}
    sf_t = {k: m_true[k] + rng.normal(0, 0.005) for k in ("chest", "waist", "hip", "neck", "thigh", "biceps")}
    p = lm_fit(skeleton_measures, sk_t, np.zeros(NP), list(SK), verbose=False)
    p = lm_fit(soft_measures, sf_t, p, list(range(len(SK), NP)), verbose=False)
    m_fit = {**skeleton_measures(p), **soft_measures(p)}
    err = {k: round((m_fit[k] - m_true[k]) * 100, 2) for k in m_true}
    print(f"trial {trial}: true height {m_true['height']*100:.1f} cm, waist {m_true['waist']*100:.1f} cm")
    print("   fit vs true body (cm):", err)
    print("   ||p_fit||", round(float(np.linalg.norm(p)), 2), " ||p_true||", round(float(np.linalg.norm(p_true)), 2),
          " cos(p_fit,p_true)=", round(float(p @ p_true / (np.linalg.norm(p) * np.linalg.norm(p_true) + 1e-9)), 2))
