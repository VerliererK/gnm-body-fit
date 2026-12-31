"""只在 BodyM train 內比較取樣位置與融合權重。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Recipe:
    mode: int
    seed: int
    method: str = "learned"
    epochs: int = 70
    swap: bool = False


CONFIGS = {
    "aligned-0": Recipe(0, 652937),
    "aligned-1": Recipe(1, 652937),
    "aligned-b-1": Recipe(1, 119062),
    "fixed-1": Recipe(1, 652937, "fixed"),
    "swap-1": Recipe(1, 652937, swap=True),
}


@dataclass(frozen=True)
class Fusion:
    members: tuple[str, ...]
    aligned_weight: float


SELECTED = (Fusion(("aligned-0",), 0.6), Fusion(("aligned-1", "aligned-b-1", "swap-1"), 0.6))
SCALE_LIMITS = (0.055, 0.095)
VIEW_LIMITS = (0.06, 0.10)
TIP_LIMITS = (0.45, 0.55)


def tags():
    return tuple(tag for spec in SELECTED for tag in spec.members)


if __name__ == "__main__":
    import argparse

    from pose_study.training.registration import train

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split", choices=("dev", "full", *(f"fold-{j}" for j in range(4))), required=True
    )
    args = parser.parse_args()
    chosen = tags() if args.split == "full" else tuple(CONFIGS)
    for tag in chosen:
        r = CONFIGS[tag]
        train(r.method, r.mode, r.seed, r.epochs, True, args.split, tag, swap=r.swap)
