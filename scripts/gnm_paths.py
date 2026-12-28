from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


def output_dir(group: str) -> Path:
    path = ROOT / "outputs" / group
    path.mkdir(parents=True, exist_ok=True)
    return path
