"""Generate natural offline Taiwanese Mandarin (zh-TW) and English (en-US) voice cues."""

import argparse
import asyncio
from pathlib import Path

import edge_tts

from gnm_paths import ROOT

VOICES = {
    "zh-TW": ("zh-TW-HsiaoChenNeural", "+0%"),
    "en": ("en-US-AvaNeural", "+0%"),
}

# Per-cue rate overrides keep posture instructions crisp and well within countdown windows:
# turn_side zh-TW +18% (~4.21s last voiced / 4.92s total) and en +15% (~4.28s last voiced / 4.56s total)
# finish all voiced content before the 8s side countdown enters 3-2-1 at 5.0s (4.82s after 180ms handoff).
PROMPT_RATES = {
    "face_front": {"zh-TW": "+10%", "en": "+5%"},
    "turn_side": {"zh-TW": "+18%", "en": "+15%"},
    "side_pose": {"zh-TW": "+18%", "en": "+15%"},
    "all_done": {"zh-TW": "+5%", "en": "+0%"},
}

PROMPTS = {
    "face_front": {
        "zh-TW": "請面向鏡頭站好，雙手稍微張開。",
        "en": "Face the camera, arms slightly out.",
    },
    "hold_steady": {
        "zh-TW": "很好，請保持不動，準備倒數。",
        "en": "Great, hold steady for the countdown.",
    },
    "count_3": {
        "zh-TW": "三",
        "en": "Three",
    },
    "count_2": {
        "zh-TW": "二",
        "en": "Two",
    },
    "count_1": {
        "zh-TW": "一",
        "en": "One",
    },
    "turn_side": {
        "zh-TW": "轉九十度，雙腳前後對齊，手臂放鬆，平視前方。",
        "en": "Turn ninety degrees. Align your feet, relax your arms, look ahead.",
    },
    "side_pose": {
        "zh-TW": "雙腳前後對齊，手臂放鬆，平視前方。",
        "en": "Align your feet, relax your arms, look ahead.",
    },
    "all_done": {
        "zh-TW": "兩張都拍好了，可以過來看照片囉。",
        "en": "Both photos are done. You can review them now.",
    },
    "arms_out": {
        "zh-TW": "雙手再稍微離開腰部一點。",
        "en": "Move your arms slightly away from your waist.",
    },
    "step_back": {
        "zh-TW": "請往後退半步，讓頭頂跟腳底都入鏡。",
        "en": "Step back half a step so your head and feet fit in frame.",
    },
    "center_body": {
        "zh-TW": "請往畫面中間站一點。",
        "en": "Move slightly toward the center of the frame.",
    },
}


async def generate(out_dir: Path, force: bool = False, keys: list[str] | None = None):
    selected = keys if keys else list(PROMPTS.keys())
    unknown = [k for k in selected if k not in PROMPTS]
    if unknown:
        raise ValueError(f"Unknown prompt keys: {', '.join(unknown)}")

    for lang, (voice, default_rate) in VOICES.items():
        lang_dir = out_dir / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        for key in selected:
            texts = PROMPTS[key]
            rate = PROMPT_RATES.get(key, {}).get(lang, default_rate)
            dest = lang_dir / f"{key}.mp3"
            if not force and dest.exists() and dest.stat().st_size > 1000:
                continue
            comm = edge_tts.Communicate(texts[lang], voice=voice, rate=rate)
            await comm.save(str(dest))
    total = sum(p.stat().st_size for p in out_dir.rglob("*.mp3"))
    count = len(list(out_dir.rglob("*.mp3")))
    print(f"Generated {count} offline voice clips in {out_dir} ({total:,} bytes)")


def main():
    parser = argparse.ArgumentParser(description="Generate offline zh-TW and en voice cues.")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing mp3 files.",
    )
    parser.add_argument(
        "--keys",
        nargs="+",
        choices=list(PROMPTS.keys()),
        help="Regenerate only the specified cue keys.",
    )
    args = parser.parse_args()
    asyncio.run(generate(ROOT / "web" / "public" / "audio", force=args.force, keys=args.keys))


if __name__ == "__main__":
    main()
