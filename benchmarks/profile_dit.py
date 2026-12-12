"""Record a single 200-frame ACE Music DiT pass on the NPU."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog="ACE Music https://acemusic.ai")
    parser.add_argument("preset", choices=("standard", "fast"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(exist_ok=False, parents=True)
    os.environ.update(
        ACE_BACKEND="ascend", ACE_ACCELERATION=args.preset, TORCH_DEVICE_BACKEND_AUTOLOAD="0"
    )
    src = Path(__file__).resolve().parents[1] / ".runtime/upstream"
    sys.path.insert(0, str(src))
    import torch
    from acemusic import _ace_accel

    _ace_accel.initialize()
    from acemusic.backend.pytorch.dit import AceMusicFlashDiT
    from torch_npu.profiler import (
        ProfilerActivity,
        ProfilerLevel,
        _ExperimentalConfig,
        profile,
        schedule,
        tensorboard_trace_handler,
    )

    device = torch.device("npu:0")
    _ace_accel.patch_audio(device)
    model = AceMusicFlashDiT(Path(os.environ.get("ACE_WEIGHTS", "/weights")) / "dit", str(device))
    req = {
        "caption": "A quiet piano trio with acoustic bass and brushes.",
        "duration_seconds": 8,
        "lyrics": "",
        "vocal_language": "zxx",
    }
    with torch.inference_mode():
        torch.manual_seed(27)
        (prompt, lyrics), _ = model._conditions(req)
        assert prompt.shape[1] == 62 and lyrics.shape[1] == 12
        inputs = (
            torch.randn(200, 128, device=device),
            model.silence.repeat(1 + 200 // len(model.silence), 1)[:200],
            torch.ones(200, device=device, dtype=torch.long),
            torch.arange(200, device=device),
            torch.ones(1, device=device),
            prompt,
            lyrics,
        )
        for _ in range(5):
            model.forward(*inputs)
        torch.npu.synchronize()
        with profile(
            activities=[ProfilerActivity.CPU, ProfilerActivity.NPU],
            record_shapes=True,
            schedule=schedule(wait=0, warmup=1, active=1, repeat=1),
            experimental_config=_ExperimentalConfig(profiler_level=ProfilerLevel.Level1),
            on_trace_ready=tensorboard_trace_handler(str(args.out.resolve())),
        ) as recorder:
            model.forward(*inputs)
            torch.npu.synchronize()
            recorder.step()
            with torch.profiler.record_function("ace_dit_forward"):
                model.forward(*inputs)
                torch.npu.synchronize()
            recorder.step()


if __name__ == "__main__":
    main()
