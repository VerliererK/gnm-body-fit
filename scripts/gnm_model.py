"""GNM Body V4 的線性形狀空間及量測分區，內部長度單位為公尺。"""

from functools import lru_cache

import numpy as np
from gnm.shape import gnm_numpy
from threadpoolctl import threadpool_limits

from gnm_weights import BODY


class Body:
    """Use correlated skeletal scales and the GNM soft tissue basis.

    The shape variables have roughly unit variance. The initial skeletal basis
    from GNM is a set of *ratios* (−1 would collapse a bone), not z-scores.
    """

    def __init__(self):
        weights = BODY.resolve()
        try:
            g = gnm_numpy.GNM.from_remote(
                version=gnm_numpy.GNMMajorVersion.V4,
                variant=gnm_numpy.GNMVariant.BODY,
                cache_dir=weights.parents[1],
            )
        except OSError as exc:
            raise RuntimeError("無法取得 GNM Body V4 模型，請檢查網路與模型快取。") from exc
        self.g = g
        self.base = np.asarray(g.template_vertex_positions, np.float64)
        self.joints = np.asarray(g.template_joint_positions, np.float64)
        self.jid = {name: i for i, name in enumerate(g.joint_names)}
        self.faces = np.asarray(g.triangles, np.int32)
        skin = np.asarray(g.vertex_group_mask("skin"), bool)
        self.surface = self.faces[skin[self.faces].all(axis=1)]
        self.parts = np.argmax(g.skinning_weights, axis=0)
        sk = [i for i, n in enumerate(g.identity_names) if n.startswith("skel_")]
        bd = [i for i, n in enumerate(g.identity_names) if n.startswith("body_")]
        # Only directions observable in body proportions. Remove finger-only
        # modes, but preserve the correlation of fingers with the other bones.
        w = np.asarray(g.skeletal_pca_mapping, float)
        scale = [i for i, idx in enumerate(sk) if "hand_" not in g.identity_names[idx]]
        u, s, _ = np.linalg.svd(w[:, scale], full_matrices=False)
        skeleton = u[:, s > 0.012].T @ w
        self.n_skel = len(skeleton)
        self.n = self.n_skel + len(bd)
        self.mapping = np.zeros((self.n, g.identity_dim))
        self.mapping[: self.n_skel, sk] = skeleton
        self.mapping[self.n_skel :, bd] = np.eye(len(bd))
        self.jac_j = np.einsum("pi,ijk->jkp", self.mapping, g.joint_identity_basis, optimize=True)
        b = g.vertex_identity_basis
        # Only project the skeletal modes, the other rows are already PCA.
        self.jac_v = np.empty((*self.base.shape, self.n), np.float32)
        self.jac_v[:, :, : self.n_skel] = np.einsum(
            "pi,ijk->jkp", skeleton.astype(np.float32), b[sk], optimize=True
        )
        self.jac_v[:, :, self.n_skel :] = b[bd].transpose(1, 2, 0)
        self.skin = skin
        self.crotch = np.flatnonzero(
            (abs(self.base[:, 0]) < 0.003)
            & (self.base[:, 1] > 0.58)
            & (self.base[:, 1] < 0.88)
            & skin
        )
        self.edges = self._sections()

    def _sections(self):
        """Edges of the triangulated surface. Exclude arms from trunk sections."""
        faces = self.surface
        edges = np.concatenate([faces[:, (0, 1)], faces[:, (1, 2)], faces[:, (2, 0)]])
        # A consistently oriented closed surface visits each edge in both directions.
        edges = edges[edges[:, 0] < edges[:, 1]]
        parts = self.parts
        jid = self.jid
        y = self.base[:, 1]

        def region(names, low=0, high=2):
            keep = np.isin(parts, [jid[n] for n in names]) & (y > low) & (y < high)
            return edges[keep[edges].all(axis=1)]

        regions = {
            "torso": region(
                [
                    "hips",
                    "spine_1",
                    "spine_2",
                    "spine_3",
                    "right_shoulder",
                    "left_shoulder",
                    "left_leg",
                    "right_leg",
                ],
                0.55,
            ),
            "neck": region(
                ["neck", "head", "spine_3", "right_shoulder", "left_shoulder"], 1.29, 1.57
            ),
        }
        for side in ("right", "left"):
            regions[side + "_leg"] = region(
                [side + "_leg", side + "_knee", side + "_foot", "hips"], 0.035, 0.95
            )
            regions[side + "_arm"] = region(
                [side + "_" + joint for joint in ("arm", "elbow", "hand")]
            )
        return regions

    def vertices(self, x):
        return self.base + (self.jac_v.reshape(-1, self.n) @ x.astype(np.float32)).reshape(-1, 3)

    def skeleton(self, x):
        return self.joints + self.jac_j @ x

    def for_height(self, height, initial=None):
        """Project onto the measured stature constraint in GNM's own space."""
        x = np.zeros(self.n) if initial is None else initial.copy()
        for _ in range(5):
            y = self.base[:, 1] + self.jac_v[:, 1] @ x
            i, j = np.argmax(y), np.argmin(y)
            delta = height - (y[i] - y[j])
            if abs(delta) < 1e-7:
                break
            x[0] += delta / (self.jac_v[i, 1, 0] - self.jac_v[j, 1, 0])
        return x


@lru_cache(maxsize=1)
def body():
    with threadpool_limits(limits=1, user_api="blas"):
        return Body()
