import importlib.util
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from ace_api import prepare, weights
from ace_api.engine import Settings


class RuntimeContracts(unittest.TestCase):
    def test_pins(self):
        files = weights.ASSETS["files"]
        self.assertEqual(len(files), 20)
        self.assertEqual(sum(r["bytes"] for r in files.values()), 10554643261)
        self.assertEqual(sum(k.endswith(".safetensors") for k in files), 4)
        for key, rec in files.items():
            self.assertNotIn("..", Path(key).parts)
            self.assertFalse(Path(key).is_absolute())
            self.assertRegex(rec["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(
            sha256((prepare.ROOT / "LICENSE-MODEL").read_bytes()).hexdigest(),
            files["LICENSE"]["sha256"],
        )
        self.assertRegex(weights.MIRROR_REV, r"^[0-9a-f]{40}$")

    def test_digest(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "model"
            rec = dict(bytes=2, sha256=sha256(b"42").hexdigest())
            self.assertFalse(weights.valid(f, rec))
            f.write_bytes(b"42")
            self.assertTrue(weights.valid(f, rec))
            f.write_bytes(b"43")
            self.assertFalse(weights.valid(f, rec))
            with self.assertRaisesRegex(ValueError, "Missing or incorrect"):
                weights.verify(Path(d))
            with self.assertRaisesRegex(ValueError, "digest"):
                prepare.extract(f, Path(d))

    def test_configuration(self):
        for backend, device in (("ascend", "npu:0"), ("cuda", "cuda:0")):
            self.assertEqual(Settings.create(backend, "graph", "m", "a").device, device)
        for b, mode, audio in (
            ("cuda", "fast", "a"),
            ("cpu", "graph", "a"),
            ("ascend", "fast", "m/log"),
        ):
            with self.assertRaises(ValueError):
                Settings.create(b, mode, "m", audio)


@unittest.skipUnless(importlib.util.find_spec("torch"), "Numerical tests run in the Pixi runtime")
class SolverAccuracy(unittest.TestCase):
    def test_challenging_lower_triangle(self):
        import torch

        from ace_api.delta import solve_pair

        torch.manual_seed(345)
        x = torch.randn(2, 4, 2, 64, 128)
        k = torch.randn_like(x)
        # Repeated, similar keys and weak decay make high powers unstable.
        a = torch.full((2, 4, 2, 64, 64), 0.83)
        a[..., 1, :, :] = torch.nn.functional.normalize(k[..., 1, :, :], dim=-1) @ (
            torch.nn.functional.normalize(k[..., 1, :, :], dim=-1).transpose(-1, -2)
        )
        actual = solve_pair(a, x, k)
        for result, rhs in zip(actual, (x, k)):
            ref = torch.linalg.solve_triangular(
                a.double(), rhs.double(), upper=False, unitriangular=True
            )
            torch.testing.assert_close(result.double(), ref, atol=5e-6, rtol=1e-5)

    def test_recurrence(self):
        import torch
        from transformers.models.qwen3_5.modeling_qwen3_5 import torch_chunk_gated_delta_rule

        from ace_api.delta import chunk

        torch.manual_seed(151)
        for length in (1, 63, 64, 65, 276):
            shape = (1, length, 2)
            q, k, v = [torch.randn(*shape, 128) for _ in range(3)]
            decay = -torch.rand(shape)
            gate = torch.rand(shape)
            kw = dict(
                output_final_state=True,
                use_qk_l2norm_in_kernel=True,
                initial_state=torch.randn(1, 2, 128, 128),
            )
            ref = torch_chunk_gated_delta_rule(q, k, v, decay, gate, **kw)
            out = chunk(q, k, v, decay, gate, **kw)
            for a, b in zip(out, ref):
                torch.testing.assert_close(a, b, atol=3e-6, rtol=1e-5)
