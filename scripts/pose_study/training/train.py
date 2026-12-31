"""訓練專用。用研究環境的 PyTorch，輸出不含訓練框架的 NumPy 權重。"""

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from pose_study.workspace import read


class Stride(nn.Module):
    def __init__(self, channels, width, kernel):
        super().__init__()
        self.kernel = kernel
        self.proj = nn.Linear(channels * kernel + 2, width)

    def forward(self, x, m):
        pad = (self.kernel - 2) // 2
        src = torch.cat([x[:, :1].expand(-1, pad, -1), x, x[:, -1:].expand(-1, pad, -1)], 1)
        h = src.unfold(1, self.kernel, 2).transpose(-2, -1).flatten(2)
        return F.silu(self.proj(torch.cat([h, m[:, None].expand(-1, h.shape[1], -1)], -1)))


class Sequence(nn.Module):
    def __init__(self, shape, *, blocks=3, width=32, kernel=4, drop=0.15):
        super().__init__()
        n, c = shape
        self.kernel = kernel
        self.seq = nn.ModuleList()
        for _ in range(blocks):
            self.seq.append(Stride(c, width, kernel))
            n, c = n // 2, width
        dim = n * width + 2
        self.drop = drop
        self.dense = nn.Linear(dim, 64)
        self.head = nn.Linear(64, 12)
        self.skip = nn.Linear(dim, 12)

    def forward(self, x, m):
        for layer in self.seq:
            x = layer(x, m)
        x = F.dropout(x, self.drop, training=self.training)
        z = torch.cat([x.flatten(1), 3 * m], 1)
        return self.head(F.silu(self.dense(z))) + self.skip(z)

    def export(self, pre):
        self.eval()
        weights = {k: v.detach().numpy().copy() for k, v in self.state_dict().items()}
        return {
            **pre,
            **weights,
            "blocks": np.asarray(len(self.seq)),
            "kernel": np.asarray(self.kernel),
        }


def score(y, pred, ids):
    _, i, c = np.unique(ids, return_inverse=True, return_counts=True)
    w = 1 / c[i] / len(c)
    e = np.abs(y[:, :3] - pred[:, :3])
    return np.array([100 * w @ (e.max(1) <= 3.0), 100 * w @ (e.max(1) > 5.0), w @ e.mean(1)])


def transfer_views(src, mode, train):
    """取出同人的六組 GNM 投影。"""
    bank = read(src / f"avatar-train-{mode}.npz")
    pos = np.searchsorted(bank["ids"], train["ids"])
    np.testing.assert_array_equal(bank["ids"][pos], train["ids"])
    x, m, s = (bank[k][:, pos] for k in ("x", "m", "s"))
    return x, m, s
