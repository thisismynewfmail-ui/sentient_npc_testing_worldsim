"""Tiny dependency-free neural networks.

MLP with tanh hidden layers, linear or sigmoid output, Adam optimiser,
mini-batch training, online updates and JSON (de)serialisation.  Used by:
  * the aesthetics judge (is a structure 'visually good'?)
  * per-NPC habit networks (learning which actions satisfied which needs)
  * the market predictor (NPC traders forecasting prices)
Sizes are small, so plain Python lists are fast enough.
"""
import json
import math
import random


def _tanh(x):
    if x > 20:
        return 1.0
    if x < -20:
        return -1.0
    return math.tanh(x)


def _sig(x):
    if x > 30:
        return 1.0
    if x < -30:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


class MLP:
    def __init__(self, sizes, out="sigmoid", seed=0, lr=0.01):
        self.sizes = list(sizes)
        self.out = out
        self.lr = lr
        rng = random.Random(seed)
        self.W = []
        self.b = []
        for i in range(len(sizes) - 1):
            n_in, n_out = sizes[i], sizes[i + 1]
            lim = math.sqrt(6.0 / (n_in + n_out))
            self.W.append([[rng.uniform(-lim, lim) for _ in range(n_in)] for _ in range(n_out)])
            self.b.append([0.0] * n_out)
        self._adam_init()
        self.steps = 0
        self.loss_ema = None

    def _adam_init(self):
        self.mW = [[[0.0] * len(r) for r in W] for W in self.W]
        self.vW = [[[0.0] * len(r) for r in W] for W in self.W]
        self.mb = [[0.0] * len(b) for b in self.b]
        self.vb = [[0.0] * len(b) for b in self.b]
        self.t = 0

    def forward(self, x, keep=False):
        acts = [list(x)]
        a = acts[0]
        L = len(self.W)
        for li in range(L):
            W, b = self.W[li], self.b[li]
            z = [sum(w * v for w, v in zip(row, a)) + bb for row, bb in zip(W, b)]
            if li < L - 1:
                a = [_tanh(v) for v in z]
            else:
                a = [_sig(v) for v in z] if self.out == "sigmoid" else z
            acts.append(a)
        return acts if keep else acts[-1]

    def predict(self, x):
        return self.forward(x)

    def train_batch(self, X, Y, epochs=1, batch=16, rng=None):
        rng = rng or random.Random(1)
        idx = list(range(len(X)))
        loss = 0.0
        for _ in range(epochs):
            rng.shuffle(idx)
            for s in range(0, len(idx), batch):
                part = idx[s:s + batch]
                loss = self._step([X[i] for i in part], [Y[i] for i in part])
        return loss

    def _step(self, X, Y):
        L = len(self.W)
        gW = [[[0.0] * len(r) for r in W] for W in self.W]
        gb = [[0.0] * len(b) for b in self.b]
        total = 0.0
        for x, y in zip(X, Y):
            acts = self.forward(x, keep=True)
            out = acts[-1]
            # dLoss/dz for the output layer (MSE; with sigmoid this is (o-y)*o*(1-o))
            if self.out == "sigmoid":
                delta = [(o - t) * o * (1 - o) for o, t in zip(out, y)]
            else:
                delta = [(o - t) for o, t in zip(out, y)]
            total += sum((o - t) ** 2 for o, t in zip(out, y))
            for li in range(L - 1, -1, -1):
                a_prev = acts[li]
                for j, dj in enumerate(delta):
                    row = gW[li][j]
                    for k, ak in enumerate(a_prev):
                        row[k] += dj * ak
                    gb[li][j] += dj
                if li > 0:
                    W = self.W[li]
                    new = []
                    for k in range(len(a_prev)):
                        s = 0.0
                        for j, dj in enumerate(delta):
                            s += W[j][k] * dj
                        new.append(s * (1 - a_prev[k] * a_prev[k]))
                    delta = new
        n = float(len(X))
        self._adam(gW, gb, n)
        loss = total / n
        self.loss_ema = loss if self.loss_ema is None else self.loss_ema * 0.95 + loss * 0.05
        self.steps += 1
        return loss

    def _adam(self, gW, gb, n, b1=0.9, b2=0.999, eps=1e-8):
        self.t += 1
        lr = self.lr * math.sqrt(1 - b2 ** self.t) / (1 - b1 ** self.t)
        for li in range(len(self.W)):
            W, mW, vW, G = self.W[li], self.mW[li], self.vW[li], gW[li]
            for j in range(len(W)):
                row, mrow, vrow, grow = W[j], mW[j], vW[j], G[j]
                for k in range(len(row)):
                    g = grow[k] / n
                    mrow[k] = b1 * mrow[k] + (1 - b1) * g
                    vrow[k] = b2 * vrow[k] + (1 - b2) * g * g
                    row[k] -= lr * mrow[k] / (math.sqrt(vrow[k]) + eps)
            b, mb, vb, g_ = self.b[li], self.mb[li], self.vb[li], gb[li]
            for j in range(len(b)):
                g = g_[j] / n
                mb[j] = b1 * mb[j] + (1 - b1) * g
                vb[j] = b2 * vb[j] + (1 - b2) * g * g
                b[j] -= lr * mb[j] / (math.sqrt(vb[j]) + eps)

    def learn(self, x, y):
        """Single online update."""
        return self._step([x], [y])

    def to_json(self):
        return {"sizes": self.sizes, "out": self.out, "lr": self.lr, "W": self.W, "b": self.b, "steps": self.steps,
                "loss": self.loss_ema}

    @classmethod
    def from_json(cls, d):
        m = cls(d["sizes"], d.get("out", "sigmoid"), 0, d.get("lr", 0.01))
        m.W = d["W"]
        m.b = d["b"]
        m.steps = d.get("steps", 0)
        m.loss_ema = d.get("loss")
        m._adam_init()
        return m

    def summary(self):
        """Compact view for the debug overlay: layer sizes, weight magnitudes, recent loss."""
        mags = []
        for W in self.W:
            s = sum(abs(w) for r in W for w in r)
            c = sum(len(r) for r in W)
            mags.append(round(s / max(1, c), 3))
        return {"sizes": self.sizes, "mean_abs_w": mags, "steps": self.steps, "loss": None if self.loss_ema is None else round(self.loss_ema, 5)}
