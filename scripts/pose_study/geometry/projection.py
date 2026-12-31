"""研究用。兩個視角共享 identity，僅在投影時套用各自的 GNM 關節旋轉。"""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from gnm.shape import gnm_common, gnm_deformation_rig
from scipy.sparse import csr_matrix

from gnm_model import body
from gnm_photos import LEVELS
from gnm_solver import Problem, profile_edges


@dataclass(frozen=True)
class Pose:
    """度數。手臂與腿為相對垂直方向的外展，其他為局部旋轉。"""

    arm: float = 45
    leg: float = 5
    pitch: float = 0
    bend: float = 0
    yaw: float = 0

    def rotations(self, b):
        angles = np.zeros((b.g.num_joints, 3))
        for side, sign in (("left", 1), ("right", -1)):
            angles[b.jid[side + "_arm"], 2] = sign * (self.arm - 45)
            angles[b.jid[side + "_leg"], 2] = sign * (self.leg - 5)
            angles[b.jid[side + "_leg"], 0] = -self.pitch
        angles[b.jid["hips"]] = (self.pitch, self.yaw, 0)
        for j in ("spine_1", "spine_2", "spine_3"):
            angles[b.jid[j], 0] = self.bend / 3
        return np.radians(angles)


GUIDE = (Pose(30, 5), Pose(6, 1))


def estimated(obs):
    """以正面手臂與小腿中軸的斜率估角，側面維持示範值。"""
    f = obs.front
    arms = (LEVELS > 0.56) & (LEVELS < 0.71) & (f.count == 3)
    legs = (LEVELS > 0.095) & (LEVELS < 0.33) & (f.count == 2)

    def angle(rows, centres, default, limits):
        if rows.sum() < 8:
            return default
        slope = np.polyfit(LEVELS[rows], centres[rows] / 2, 1)[0]
        return float(np.clip(np.degrees(np.arctan(-slope)), *limits))

    arm = angle(arms, f.span - f.arms / 2, 6 if "arms" in obs.flags else 30, (3, 58))
    leg = angle(legs, f.span - f.total / 2, 5, (-2, 18))
    return Pose(arm, leg), GUIDE[1]


@lru_cache(maxsize=2)
def _regions(envelope):
    b = body()
    edges = {k: b.edges[k] for k in ("torso", "left_leg")}
    if envelope:
        edges["left_leg"] = np.vstack([b.edges["left_leg"], b.edges["right_leg"]])
        edges["torso"] = np.vstack([b.edges[k] for k in ("torso", "left_arm", "right_arm")])
    ids = np.unique(np.concatenate(list(edges.values())))
    rig = b.g.deformation_rig
    return (
        ids,
        {k: np.searchsorted(ids, v) for k, v in edges.items()},
        csr_matrix(rig.skinning_weights[:, ids].T, dtype=float),
    )


class Projection:
    """GNM V4 固定旋轉後對 identity 是 affine，保留 helper joints 的 twist。"""

    def __init__(self, pose, envelope=False):
        b = body()
        g, rig = b.g, b.g.deformation_rig
        self.ids, self.edges, weights = _regions(envelope)
        rot = pose.rotations(b)
        # Joint positions, including parents, move with identity. Propagate
        # the template and every basis vector through FK in a single batch.
        joints = np.concatenate([b.joints[None], b.jac_j.transpose(2, 0, 1)])
        transforms = gnm_common.joint_transforms_world(
            joints,
            np.broadcast_to(rot, joints.shape),
            np.zeros((len(joints), 3)),
            g.joint_parent_indices,
        )
        deformed = gnm_deformation_rig.deformation_joint_transforms_world(
            transforms[0], rot, g.bone_aligned_template_joint_orientations, rig
        )
        r = deformed[:, :3, :3]
        control = rig.control_joint_indices
        # Helpers twist at the control joint. Rotation is constant over x.
        offsets = transforms[:, :, :3, 3][:, control] - (r @ joints[:, control, :, None])[..., 0]
        trans = weights @ offsets.transpose(1, 2, 0).reshape(len(control), -1)
        trans = trans.reshape(len(self.ids), 3, -1)
        vertex_rot = (weights @ r.reshape(-1, 9)).reshape(-1, 3, 3)
        self.base = (vertex_rot @ b.base[self.ids, :, None])[..., 0] + trans[:, :, 0]
        self.basis = vertex_rot.astype(np.float32) @ b.jac_v[self.ids] + trans[:, :, 1:].astype(
            np.float32
        )

    def vertices(self, identity):
        delta = self.basis.reshape(-1, len(identity)) @ identity.astype(np.float32)
        return self.base + delta.reshape(-1, 3)


@lru_cache(maxsize=6)
def projection(pose, envelope=False):
    return Projection(pose, envelope)


class PosedProblem(Problem):
    def __init__(self, obs, height, weight, targets, poses):
        super().__init__(obs, height, weight, targets)
        self.projections = [None if p == Pose() else projection(p) for p in poses]

    def _project(self, identity, centred, view, region, ys):
        camera = self.projections[view]
        if camera is None:
            return super()._project(identity, centred, view, region, ys)
        vertices = camera.vertices(identity)
        vertices[:, 1] -= self.height * 0.5
        return profile_edges(
            vertices, camera.basis, camera.edges[region], ys, view * 2, self.distance
        )
