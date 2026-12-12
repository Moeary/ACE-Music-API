# Copyright 2025 The Qwen Team and The HuggingFace Inc. team. All rights reserved.
# Licensed under the Apache License, Version 2.0. See LICENSE.
# Modified by Moeary for the Ascend audio backend.
"""FP32 Gated DeltaNet for ACE's audio worker on Ascend.

Adapted by Moeary from the Qwen3.5 chunk recurrence in Transformers 5.20.2
(Apache-2.0). Replaces both AI CPU solves with a paired block inverse,
reuses the decay factors and assembles only the requested output chunks.
See THIRD_PARTY.md. Weights are unchanged.
"""

from functools import lru_cache


@lru_cache(maxsize=2)
def _parts(n, device):
    import torch

    # Split (i,j) by the highest bit at which row and column differ.
    masks = [
        [[int(i > j and (i ^ j).bit_length() == d) for j in range(n)] for i in range(n)]
        for d in range(1, n.bit_length())
    ]
    data = torch.tensor(masks, dtype=torch.float32, device=device)
    return torch.eye(n, dtype=torch.float32, device=device), data.unbind()


def solve_pair(system, values, keys):
    import torch

    n = system.shape[-1]
    if n != 64 or system.dtype != torch.float32 or system.shape[-2] != n:
        raise ValueError("Expected FP32 64x64 matrices")
    # inv([[A, 0], [B, C]]) = [[A^-1, 0], [-C^-1 B A^-1, C^-1]].
    # Each scale updates only previously empty off-diagonal blocks. Both
    # right-hand sides share the inverse. No powers of the triangular part.
    eye, masks = _parts(n, system.device)
    inverse = eye - system * masks[0]
    for mask in masks[1:]:
        inverse = inverse - inverse @ ((system * mask) @ inverse)
    res = inverse @ torch.cat((values, keys), dim=-1)
    return res.split((values.shape[-1], keys.shape[-1]), dim=-1)


def chunk(
    query,
    key,
    value,
    g,
    beta,
    chunk_size=64,
    initial_state=None,
    output_final_state=False,
    use_qk_l2norm_in_kernel=False,
    **kwargs,
):
    # Gated DeltaNet recurrence, following Qwen3.5's FP32 log-decay formulation.
    import torch
    from torch.nn import functional as F

    batch, length, heads, dim = query.shape
    out_dim = value.shape[-1]
    if heads != value.shape[2] or heads != key.shape[2] or chunk_size != 64:
        raise ValueError("Unsupported head layout or chunk size")
    dtype = query.dtype
    q, k, v, beta, decay = [
        x.transpose(1, 2).to(torch.float32, memory_format=torch.contiguous_format)
        for x in (query, key, value, beta, g)
    ]
    if use_qk_l2norm_in_kernel:
        q = q * torch.rsqrt((q * q).sum(-1, keepdim=True) + 1e-6)
        k = k * torch.rsqrt((k * k).sum(-1, keepdim=True) + 1e-6)
    q = q * (dim**-0.5)
    extra = (-length) % chunk_size
    size = length + extra
    q, k, v = (F.pad(x, (0, 0, 0, extra)) for x in (q, k, v))
    beta = F.pad(beta, (0, extra)).unsqueeze(-1)
    decay = F.pad(decay, (0, extra)).reshape(batch, heads, -1, chunk_size)
    q, k, kb, vb = (
        x.reshape(batch, heads, -1, chunk_size, x.shape[-1]) for x in (q, k, k * beta, v * beta)
    )
    ahead = torch.ones((chunk_size, chunk_size), device=q.device, dtype=torch.bool).triu(1)
    cumulative = decay.cumsum(-1)
    distance = cumulative.unsqueeze(-1) - cumulative.unsqueeze(-2)
    factors = distance.masked_fill(ahead, float("-inf")).exp()
    kt = k.transpose(-1, -2)
    slope = cumulative.exp().unsqueeze(-1)
    attention = (q @ kt) * factors
    u, r = solve_pair((kb @ kt) * factors, vb, kb * slope)
    carry = q.new_zeros(batch, heads, dim, out_dim) if initial_state is None else initial_state.to(q)
    read = q * slope
    write = k * (cumulative[..., -1:] - cumulative).exp().unsqueeze(-1)
    discount = cumulative[..., -1].exp()[..., None, None]
    outputs = []
    for i in range(size // chunk_size):
        adjust = u[:, :, i] - r[:, :, i] @ carry
        outputs.append(read[:, :, i] @ carry + attention[:, :, i] @ adjust)
        carry = carry * discount[:, :, i] + write[:, :, i].transpose(-1, -2) @ adjust
    out = torch.cat(outputs, dim=2)[:, :, :length].transpose(1, 2)
    return out.to(dtype, memory_format=torch.contiguous_format), carry if output_final_state else None
