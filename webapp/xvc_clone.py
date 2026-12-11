"""Clone the guided tour's voice-over into another voice with X-VC. Runs inside an X-VC checkout, with its Python:

    cd ~/Documents/Sep2026/work/haru-model/X-VC
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=. .venv/bin/python /path/to/webapp/xvc_clone.py \\
        SOURCE_TOUR_DIR REFERENCE.wav OUT_DIR

Normally started by `python -m webapp.tour_voices clone`. Each cue is converted in one pass (no short-chunk joins),
keeps its exact length so the presenter's lips still match, gets the decoder's periodic clicks reduced, and is written
as OUT_DIR/audio/<cue>.mp3 with OUT_DIR/clips.json. Local only: no downloads, no paid calls.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import torch
from bins.file_inference import convert_offline_array
from bins.infer_utils import load_target_as_tensors, precompute_conditions, run_stream_chunk_forward, to_numpy_audio
from models.codec.sac.model import XVC
from models.codec.sac.utils import process_audio
from omegaconf import OmegaConf
from transformers import WhisperFeatureExtractor

HOP = 1280  # X-VC's latent hop at 16 kHz


def load_model(work: Path, device: torch.device):
    """The generator checkpoint carries all semantic encoder weights: build that encoder locally instead of fetching
    the GLM-4 tokenizer."""
    cfg = OmegaConf.load("configs/xvc.yaml")
    semantic = cfg.model.generator.semantic_encoder
    semantic.encoder.from_pretrained = None
    semantic.encoder.config.update({
        "d_model": 1280, "num_mel_bins": 128, "encoder_attention_heads": 20, "encoder_ffn_dim": 5120,
        "encoder_layers": 32, "max_source_positions": 1500, "encoder_causal_convolution": True,
        "pooling_kernel_size": 4, "pooling_position": 16, "pooling_type": "avg", "quantize_causal_block_size": 200,
        "quantize_ema_decay": 0.99, "quantize_encoder_only": True, "quantize_position": 16,
        "quantize_vocab_size": 16384, "pad_token_id": 50256,
    })  # fmt: skip
    extractor = work / "feature-extractor"
    WhisperFeatureExtractor(feature_size=128, sampling_rate=16000, hop_length=160).save_pretrained(extractor)
    semantic.cfg.local_ckpt = str(extractor)
    OmegaConf.save(cfg, work / "offline.yaml")
    model = XVC.load_from_checkpoint(work / "offline.yaml", "ckpts/xvc.pt", device, ema_load=False)
    model.remove_weight_norm()
    return model.eval(), cfg


def declick(a: np.ndarray) -> np.ndarray:
    """The decoder can put an impulse at one phase of its 20 ms frame: reduce only energy above the speech around it."""
    a = a.copy()
    centers = np.arange(227, len(a) - 31, 320)
    offsets, around = np.arange(-7, 8), np.r_[np.arange(-31, -7), np.arange(8, 32)]
    local = np.max(np.abs(a[centers[:, None] + around]), axis=1)
    excess = np.maximum(0, a[centers] - np.maximum(0.07, local * 1.22))
    a[centers[:, None] + offsets] -= excess[:, None] * np.exp(-0.5 * (offsets / 2.1) ** 2)[None, :]
    return a


def main() -> None:
    source, reference, out = (Path(p).resolve() for p in sys.argv[1:4])
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    torch.set_num_threads(2)
    with tempfile.TemporaryDirectory() as tmp:
        model, cfg = load_model(Path(tmp), device)
        rate = int(cfg.sample_rate)
        target, target_cond = load_target_as_tensors(str(reference), cfg, device, HOP, False)
        speaker, frame = precompute_conditions(model, target, target_cond)

        def window(chunk):
            tensor = torch.from_numpy(chunk).view(1, 1, -1).to(device)
            return to_numpy_audio(run_stream_chunk_forward(model, tensor, speaker, frame))

        cues = json.loads((source / "narration.json").read_text())["cues"]
        (out / "audio").mkdir(parents=True, exist_ok=True)
        clips = {}
        for n, cue in enumerate(cues, 1):
            mp3_in = source / "audio" / f"{cue['id']}.mp3"
            if not mp3_in.exists():
                continue
            wav = process_audio(str(mp3_in), cfg)
            pad = HOP * 2  # quiet room around the cue, cut off again so the length is unchanged
            audio = convert_offline_array(window, np.pad(wav, (pad, pad)), rate, HOP)[pad : pad + len(wav)].copy()
            assert len(audio) == len(wav) and np.isfinite(audio).all()
            fade = (0.5 - 0.5 * np.cos(np.linspace(0, np.pi, round(0.015 * rate)))).astype(np.float32)
            audio[: len(fade)] *= fade
            audio[-len(fade) :] *= fade[::-1]
            audio = declick(audio)
            rms = float(np.sqrt(np.mean(np.square(audio))))
            audio *= min(10 ** (-21 / 20) / max(rms, 1e-6), 0.86 / max(float(np.max(np.abs(audio))), 1e-6))
            mp3 = out / "audio" / f"{cue['id']}.mp3"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "f32le", "-ar", str(rate), "-ac", "1",
                            "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "96k", "-ar", "24000", str(mp3)],
                           input=audio.astype("<f4").tobytes(), check=True)  # fmt: skip
            clips[cue["id"]] = {
                "v": hashlib.sha256(mp3.read_bytes()).hexdigest()[:12],
                "seconds": round(len(wav) / rate, 3),
            }
            print(f"{n:2}/{len(cues)} {cue['id']:12} {len(wav) / rate:5.2f}s", flush=True)
    (out / "clips.json").write_text(json.dumps(clips, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
