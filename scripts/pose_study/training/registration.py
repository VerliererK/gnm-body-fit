"""用兩條獨立單調折線對齊正側輪廓，對照組固定取樣位置。"""

import argparse
import copy
import time

import numpy as np
import torch
from torch import nn

from pose_study.sequence import design, predict_sequence, standardize
from pose_study.training.partners import pair_indices
from pose_study.training.train import Sequence, Stride, score, transfer_views
from pose_study.workspace import read, stage

KNOTS = (0, 16, 33, 43, 52, 61, 69, 78, 87, 95)


def basis():
    # Offsets at adjacent landmarks differ by <7 layers. All intervals
    # span at least 8 layers, so the map is strictly increasing.
    unit = np.eye(len(KNOTS))
    return torch.tensor(
        np.stack([np.interp(np.arange(96), KNOTS, row) for row in unit[1:-1]]), dtype=torch.float32
    )


def sample(x, index):
    i = index.floor().long().clamp(0, x.shape[1] - 2)
    v = index - i
    return x.gather(1, i) * (1 - v) + x.gather(1, i + 1) * v


class Register(nn.Module):
    def __init__(self, pre, mode):
        super().__init__()
        self.model = Sequence((96, 14), width=48, drop=0.21)
        self.layers = nn.ModuleList([Stride(14, 24, 6), Stride(24, 24, 4), Stride(24, 20, 4)])
        self.offset = nn.Linear(242, 2 * (len(KNOTS) - 2))
        nn.init.zeros_(self.offset.bias)
        nn.init.normal_(self.offset.weight, 0.0, 0.002)
        self.register_buffer("mean", torch.from_numpy(pre["mean"]))
        self.register_buffer("std", torch.from_numpy(pre["std"]))
        self.register_buffer("basis", basis())
        self.register_buffer("axis", torch.arange(96)[None, :, None])
        self.register_buffer("view", torch.tensor([0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 1, 0, 1]))
        self.mode = mode

    def coords(self, x, m):
        z = x
        for layer in self.layers:
            z = layer(z, m)
        offset = self.offset(torch.cat([z.flatten(1), m], dim=1)).reshape(len(x), 2, -1)
        return self.axis + (3.45 * torch.tanh(offset) @ self.basis).transpose(1, 2)

    def regrid(self, x, where):
        raw = sample(x * self.std + self.mean, where[:, :, self.view])
        return ((raw - self.mean) / self.std).clip(-5.0, 5.0)

    def forward(self, x, m):
        if self.mode == "fixed":
            return self.model(x, m), 0.0
        coord = self.coords(x, m)
        diff = coord - self.axis
        smooth = diff.square().mean() * 0.014 + diff.diff(dim=1).square().mean() * 0.4
        return self.model(self.regrid(x, coord), m), smooth


def export(net, pre):
    params = net.model.export(pre)
    if net.mode != "fixed":
        params.update(
            {
                "warp." + k: t.detach().numpy().copy()
                for k, t in net.state_dict().items()
                if k.startswith(("layers.", "offset.")) or k in ("basis", "view")
            }
        )
    return params


def perturb(net, x):
    n = len(x)
    shift = torch.randn(n, 2, len(KNOTS) - 2) * 0.75 + torch.randn(n, 1, 1)
    return net.axis + (shift.clip(-2.7, 2.7) @ net.basis).transpose(1, 2)


def train(
    method, mode, seed, epochs, transfer, split="dev", tag=None, swap=False, labels_only=False
):
    start = time.monotonic()
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(1)
    rng = np.random.default_rng(seed)
    root = stage(split)
    base = read(root / "train.npz")
    ids = base["ids"]
    y = base["y"].astype(np.float32)
    if not labels_only:
        teacher = np.load(root / f"teacher-{mode}.npy", allow_pickle=False).astype(np.float32)
        y += 0.45 * (teacher - y)
    data = [read(root / f"inputs-rect-{mode}-{j}.npz") for j in range(5)]
    x, m, s = [np.stack([d[k] for d in data]) for k in ("x", "m", "s")]
    lookup = [0] * 6 + [1, 2, 3, 4]
    if transfer:
        extra = transfer_views(root, mode, base)
        lookup += list(range(5, 5 + len(extra[0])))
        x, m, s = [np.concatenate([a, b]) for a, b in zip((x, m, s), extra, strict=True)]
    weights = np.bincount(ids)[ids] ** (-0.6)
    check = x[0, :48].copy(), m[0, :48].copy(), s[0, :48].copy()
    pre = {
        "mean": x.mean((0, 1)),
        "std": x.std((0, 1)).clip(0.002),
        "m_mean": m.mean((0, 1)),
        "m_std": m.std((0, 1)),
    }
    x, m = standardize(x, m, pre)
    rows = design(m.reshape(-1, 2))
    z = y[None] / s
    trend = np.linalg.lstsq(rows, z.reshape(-1, 12), rcond=None)[0]
    delta = z - (rows @ trend).reshape(z.shape)
    units = delta.std((0, 1)).clip(0.1)
    x, m, t, r = map(torch.from_numpy, (x, m, delta / units, s * units))
    pre.update(trend=trend, unit=units)
    val = None
    if split != "full":
        val = read(root / f"holdout-rect-{mode}.npz")
        vx, vm = map(torch.from_numpy, standardize(val["x"], val["m"], pre))
    net = Register(pre, method)
    if swap:
        if not mode:
            raise ValueError("跨次配對須使用相同身高與體重的 HW 通道。")
        cross = np.random.default_rng(seed + 901)
    avg = copy.deepcopy(net).eval().requires_grad_(False)
    optimizer = torch.optim.AdamW(net.parameters(), lr=0.0022, weight_decay=0.1)
    wt = torch.from_numpy((weights / weights.mean()).astype(np.float32))
    task = torch.ones(12)
    task[3:] = 0.22
    tag = tag or f"reg-{mode}-{method}-{seed}-{int(transfer)}"
    dest = root / tag
    dest.mkdir(exist_ok=True, mode=0o700)
    for epoch in range(1, epochs + 1):
        for group in optimizer.param_groups:
            group["lr"] = 0.0022 * (0.55 + 0.45 * np.cos(np.pi * (epoch - 1) / epochs))
        if swap:
            other = pair_indices(ids, cross)
            if not torch.equal(m[0], m[0, other]):
                raise ValueError("跨次配對的橫向尺度不同。")
            view = torch.from_numpy(cross.integers(-1, 2, len(ids)))
        order = rng.permutation(len(ids))
        for j in range(0, len(order), 128):
            i = order[j : j + 128]
            k = rng.choice(lookup, len(i))
            a, b = x[k, i], m[k, i]
            if swap:
                # Leave the pair intact or change one view. Real images and
                # their jittered copies retain the same augmentation index.
                replace = (view[i, None] == net.view) & torch.from_numpy(k < 5)[:, None]
                a = torch.where(replace[:, None, :], x[k, other[i]], a)
            # Same augmentation, initialization and RNG for the fixed control.
            moved = net.regrid(a, perturb(net, a))
            mask = torch.rand(len(i), 1, 1) < 0.32
            a = torch.where(mask, moved, a) + 0.02 * torch.randn(len(i), 1, 14)
            output, extra = net(a, b)
            error = output - t[k, i]
            reward = torch.sigmoid((3.0 - (error * r[k, i])[:, :3].abs()) / 0.85).prod(-1)
            cost = ((torch.hypot(error, torch.tensor(0.55)) - 0.55) * task).sum(-1)
            loss = extra + ((cost - reward) * wt[i]).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 2.0)
            optimizer.step()
            with torch.no_grad():
                torch._foreach_lerp_(list(avg.parameters()), list(net.parameters()), 0.04)
        if val is not None and (epoch == epochs or split == "dev" and epoch in (10, 30, 50)):
            preds = []
            with torch.no_grad():
                for a, b, c in zip(vx, vm, val["s"], strict=True):
                    output = torch.cat(
                        [avg(a[k : k + 128], b[k : k + 128])[0] for k in range(0, len(a), 128)]
                    )
                    preds.append((output.numpy() * units + design(b.numpy()) @ trend) * c)
                shift = (
                    (avg.coords(vx[0], vm[0]) - avg.axis).abs().mean((0, 1)).numpy()
                    if method != "fixed"
                    else np.zeros(2)
                )
            stats = np.stack([score(val["y"], p, val["ids"]) for p in preds])
            print(
                tag,
                epoch,
                stats[:, 0].round(2),
                stats[:, 1].round(2),
                stats[:, 2].round(3),
                "mean shift",
                shift.round(3),
                "s",
                round(time.monotonic() - start, 1),
                flush=True,
            )
            np.save(dest / f"dev-{epoch}.npy", np.stack(preds))
            np.savez_compressed(dest / f"model-{epoch}.npz", **export(avg, pre))
    model = export(avg, pre)
    with torch.no_grad():
        truth = avg(x[0, :48], m[0, :48])[0].numpy()
    target = (truth * units + design(m[0, :48].numpy()) @ trend) * s[0, :48]
    pred = predict_sequence(model, *check)
    np.testing.assert_allclose(pred, target, rtol=2.0e-6, atol=5.0e-5)
    print(split, tag, "max NumPy difference cm", abs(pred - target).max(), flush=True)
    np.savez_compressed(dest / "model.npz", **model)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--method", choices=("fixed", "learned"), required=True)
    p.add_argument("--mode", type=int, choices=(0, 1), default=1)
    p.add_argument("--seed", type=int, default=652937)
    p.add_argument("--epochs", type=int, default=70)
    p.add_argument("--transfer", action="store_true")
    p.add_argument(
        "--split", choices=("dev", "full", *(f"fold-{j}" for j in range(4))), default="dev"
    )
    p.add_argument("--tag")
    p.add_argument("--swap", action="store_true")
    p.add_argument("--labels-only", action="store_true", help="只使用原始尺寸標註作為訓練目標。")
    train(**vars(p.parse_args()))
