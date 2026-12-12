"""Worker-local kernels. Never alias torch.cuda to torch.npu."""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace


def initialize():
    if os.environ.get("ACE_BACKEND") != "ascend":
        return
    import torch
    import torch_npu  # noqa: F401

    if not torch.npu.is_available() or torch.npu.device_count() != 1:
        raise RuntimeError("Expose exactly one Ascend device")
    torch.npu.set_device(0)
    torch.npu.matmul.allow_hf32 = False


class _State:
    """One graph's scratch buffers, with just the Qwen3.5 decode cache interface."""

    def __init__(self, idx, source):
        import torch

        self.conv = torch.empty_like(source.conv_states[0])
        self.recurrent = torch.empty_like(source.recurrent_states[0])
        self.layers = {
            idx: SimpleNamespace(
                record_past=False, conv_states=[self.conv], recurrent_states=[self.recurrent]
            )
        }

    def restore(self, source):
        self.conv.copy_(source.conv_states[0])
        self.recurrent.copy_(source.recurrent_states[0])

    def commit(self, source):
        source.conv_states[0].copy_(self.conv)
        source.recurrent_states[0].copy_(self.recurrent)

    def has_previous_state(self, i, state_idx=0):
        return True

    def update_recurrent_state(self, state, i, *args, **kw):
        self.recurrent.copy_(state)
        return self.recurrent


class _Replay:
    """Single-token, single-request capture. The upstream worker serializes LM calls."""

    def __init__(self, forward, idx, hidden, source):
        import torch

        device = getattr(torch, hidden.device.type)
        self.state = _State(idx, source)
        self.hidden = torch.empty_like(hidden)
        self.graph = getattr(device, "NPUGraph" if hidden.device.type == "npu" else "CUDAGraph")()
        self.stream = device.Stream()

        def run():
            return forward(self.hidden, position_embeddings=None, past_key_values=self.state)

        self.hidden.copy_(hidden)
        self.state.restore(source)
        self.stream.wait_stream(device.current_stream())
        with device.stream(self.stream):
            for _ in range(2):
                run()
        device.current_stream().wait_stream(self.stream)
        device.synchronize()
        with device.graph(self.graph, stream=self.stream):
            self.out = run()

    def __call__(self, hidden, source):
        self.hidden.copy_(hidden)
        # Replay must never continue from a previous request's state.
        self.state.restore(source)
        self.graph.replay()
        self.state.commit(source)
        return self.out.clone()


def _wrap(layer):
    import torch

    original = layer.forward
    idx = layer.linear_attn.layer_idx
    replay = None

    def forward(hidden_states, *args, **kwargs):
        nonlocal replay
        cache = kwargs.get("past_key_values")
        if (
            args
            or hidden_states.shape[:2] != (1, 1)
            or not torch.is_inference_mode_enabled()
            or kwargs.get("attention_mask") is not None
            or cache is None
            or not cache.has_previous_state(idx, state_idx=0)
        ):
            return original(hidden_states, *args, **kwargs)
        source = cache.layers[idx]
        if getattr(source, "record_past", False):
            return original(hidden_states, *args, **kwargs)
        if replay is None:
            replay = _Replay(original, idx, hidden_states, source)
            if idx == 0:
                print(f"ACE graph captured on {hidden_states.device}", file=sys.stderr, flush=True)
        return replay(hidden_states, source)

    layer.forward = forward


def patch_lm(model, device):
    expected = {"ascend": "npu", "cuda": "cuda"}.get(os.environ.get("ACE_BACKEND"))
    if expected and device.type != expected:
        raise RuntimeError("Language model not assigned to the requested accelerator")
    if not expected or os.environ.get("ACE_ACCELERATION", "standard") == "standard":
        return
    from transformers.models.qwen3_5.modeling_qwen3_5 import Qwen3_5DecoderLayer

    count = 0
    for layer in model.model.layers.modules():
        if isinstance(layer, Qwen3_5DecoderLayer) and layer.block_type == "linear_attention":
            _wrap(layer)
            count += 1
    if not count:
        raise RuntimeError("Incompatible Transformers layer layout")
    print(f"ACE graph enabled for {count} linear layers", file=sys.stderr, flush=True)


def patch_audio(device):
    """Runs in the audio process only. Leave the LM prefix/decoder cache alone."""
    if os.environ.get("ACE_BACKEND") != "ascend":
        return
    if device.type != "npu":
        raise RuntimeError("Audio models require an NPU")
    if os.environ.get("ACE_ACCELERATION") != "fast":
        return

    from transformers.models.qwen3_5 import modeling_qwen3_5 as qwen

    from ._ace_delta import chunk

    original = qwen.torch_chunk_gated_delta_rule

    def dispatch(query, key, value, *args, **kwargs):
        if (
            query.device.type == "npu"
            and query.shape[2] == key.shape[2] == value.shape[2]
            and kwargs.get("chunk_size", 64) == 64
        ):
            return chunk(query, key, value, *args, **kwargs)
        return original(query, key, value, *args, **kwargs)

    qwen.torch_chunk_gated_delta_rule = dispatch
    print("ACE DiT FP32 block solver enabled", file=sys.stderr, flush=True)
