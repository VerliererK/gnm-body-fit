"""Shared skin-contour measurements for gnm_fit5 and gnm_photo_eval."""

import numpy as np
import trimesh


def girths(vertices, faces, joints, jid):
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)

    def contours(origin, normal):
        section = mesh.section(plane_origin=origin, plane_normal=normal)
        if section is None:
            return []
        return [loop for loop in section.discrete if len(loop) >= 4]

    def perimeter(loop):
        return float(np.linalg.norm(loop - np.roll(loop, 1, axis=0), axis=1).sum())

    def torso(height):
        loops = contours([0, height, 0], [0, 1, 0])
        return max((perimeter(loop) for loop in loops if abs(loop[:, 0].mean()) < 0.09),
                   default=np.nan)

    def axial(first, last, fraction):
        start, end = joints[jid[first]], joints[jid[last]]
        axis = end - start
        origin = start + fraction * axis
        loops = contours(origin, axis)
        if not loops:
            return np.nan
        # The oblique plane can cross the torso or the other limb as well.
        return perimeter(min(loops, key=lambda loop: np.linalg.norm(loop.mean(0) - origin)))

    height = float(np.ptp(vertices[:, 1]))
    arms = [axial(f"{side}_arm", f"{side}_elbow", 0.5) for side in ("left", "right")]
    return {
        "chest": torso(joints[jid["left_arm"], 1] - 0.13),
        "waist": torso(0.615 * height),
        "hip": torso(0.545 * height),
        "neck": axial("neck", "head", 0.5),
        "thigh": axial("left_leg", "left_knee", 0.40),
        "biceps": float(np.mean(arms)),
    }
