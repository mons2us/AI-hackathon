"""형상 AI (DeepSDF 방식 auto-decoder) · 물리 AI (FNO) — 13_AI학습_일체형/ai/deepsdf.py · surrogate.py (P01) 와 같은 구조.
템플릿 거치대마다 격자가 달라 격자 크기 · 모드 수만 문제에 맞춤. 물리 AI 는 스칼라(진동수 · 흔들림 · 충격 응력 · 층간)만 예측."""
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def penc(p, nf):
    f = (2.0 ** torch.arange(nf, device=p.device)) * np.pi
    a = p[..., None] * f
    return torch.cat([p, torch.sin(a).flatten(-2), torch.cos(a).flatten(-2)], -1)


class Decoder(nn.Module):
    """형상 AI: 잠재 벡터 z + 좌표 → 점유 logit. 8층 MLP, 4층에서 입력을 다시 붙이는 skip (DeepSDF 원 구조)."""

    def __init__(self, ld=16, nf=4, hid=128):
        super().__init__()
        self.ld, self.nf = ld, nf
        din = ld + 3 + 6 * nf
        self.l1 = nn.ModuleList([nn.Linear(din, hid)] + [nn.Linear(hid, hid) for _ in range(3)])
        self.l2 = nn.ModuleList([nn.Linear(hid + din, hid)] + [nn.Linear(hid, hid) for _ in range(2)])
        self.out = nn.Linear(hid, 1)

    def forward(self, z, p):          # z (B, ld), p (M, 3) → (B, M)
        B, M = z.shape[0], p.shape[0]
        x = torch.cat([z[:, None].expand(B, M, -1), penc(p, self.nf)[None].expand(B, M, -1)], -1)
        h = x
        for l in self.l1:
            h = F.softplus(l(h), beta=100)
        h = torch.cat([h, x], -1)
        for l in self.l2:
            h = F.softplus(l(h), beta=100)
        return self.out(h)[..., 0]


class SpectralConv3d(nn.Module):
    def __init__(self, cin, cout, m1, m2, m3):
        super().__init__()
        self.m = (m1, m2, m3)
        s = 1 / (cin * cout)
        self.w = nn.ParameterList([nn.Parameter(s * torch.randn(cin, cout, m1, m2, m3, dtype=torch.cfloat)) for _ in range(4)])

    def forward(self, x):
        B, C, D, H, W = x.shape
        m1, m2, m3 = self.m
        X = torch.fft.rfftn(x, dim=(-3, -2, -1))
        out = torch.zeros(B, self.w[0].shape[1], D, H, W // 2 + 1, dtype=torch.cfloat, device=x.device)
        mul = lambda a, w: torch.einsum("bixyz,ioxyz->boxyz", a, w)   # noqa: E731
        out[:, :, :m1, :m2, :m3] = mul(X[:, :, :m1, :m2, :m3], self.w[0])
        out[:, :, -m1:, :m2, :m3] = mul(X[:, :, -m1:, :m2, :m3], self.w[1])
        out[:, :, :m1, -m2:, :m3] = mul(X[:, :, :m1, -m2:, :m3], self.w[2])
        out[:, :, -m1:, -m2:, :m3] = mul(X[:, :, -m1:, -m2:, :m3], self.w[3])
        return torch.fft.irfftn(out, s=(D, H, W), dim=(-3, -2, -1))


class FNO3D(nn.Module):
    """물리 AI: 입력 = 점유 + 좌표 3채널 (nz, ny, nx), 출력 = 스칼라 n_out 개 (정규화 값)."""

    def __init__(self, n_out=4, width=12, modes=(8, 5, 12), layers=4):
        super().__init__()
        self.lift = nn.Conv3d(4, width, 1)
        self.spec = nn.ModuleList([SpectralConv3d(width, width, *modes) for _ in range(layers)])
        self.pw = nn.ModuleList([nn.Conv3d(width, width, 1) for _ in range(layers)])
        self.head = nn.Sequential(nn.Linear(2 * width, 128), nn.GELU(), nn.Linear(128, n_out))

    def forward(self, g, coords):
        x = self.lift(torch.cat([g, coords.expand(g.shape[0], -1, -1, -1, -1)], 1))
        for s, w in zip(self.spec, self.pw):
            x = F.gelu(s(x) + w(x))
        return self.head(torch.cat([x.mean((2, 3, 4)), x.amax((2, 3, 4))], 1))
