"""Generate natural offline Taiwanese Mandarin (zh-TW) and English (en-US) voice cues."""

import asyncio
from pathlib import Path

import edge_tts

from gnm_paths import ROOT

VOICES = {
    "zh-TW": ("zh-TW-HsiaoChenNeural", "+0%"),
    "en": ("en-US-AvaNeural", "+0%"),
}

PROMPTS = {
    "face_front": {
        "zh-TW": "請面向鏡頭站好，雙手稍微張開。",
        "en": "Face the camera with your arms slightly out.",
    },
    "hold_steady": {
        "zh-TW": "很好，請保持不動，準備倒數。",
        "en": "Great, hold steady for the countdown.",
    },
    "countdown": {
        "zh-TW": "三、二、一。",
        "en": "Three, two, one.",
    },
    "turn_side": {
        "zh-TW": "正面拍好了，請原地轉九十度，手臂自然放鬆，眼睛看前面。",
        "en": "Front shot done. Turn ninety degrees in place, relax your arms, and look ahead.",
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


async def generate(out_dir: Path):
    for lang, (voice, rate) in VOICES.items():
        lang_dir = out_dir / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        for key, texts in PROMPTS.items():
            dest = lang_dir / f"{key}.mp3"
            if dest.exists() and dest.stat().st_size > 1000:
                continue
            comm = edge_tts.Communicate(texts[lang], voice=voice, rate=rate)
            await comm.save(str(dest))
    total = sum(p.stat().st_size for p in out_dir.rglob("*.mp3"))
    count = len(list(out_dir.rglob("*.mp3")))
    print(f"Generated {count} offline voice clips in {out_dir} ({total:,} bytes)")


def main():
    asyncio.run(generate(ROOT / "web" / "public" / "audio"))


if __name__ == "__main__":
    main()
