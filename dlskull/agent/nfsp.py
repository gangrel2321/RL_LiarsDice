"""Neural Fictitious Self-Play (NFSP) agent for Skull.

NFSP (Heinrich & Silver, 2016) learns an approximate equilibrium in an
imperfect-information game by combining two learners in one agent:

* a **best-response** network -- a DQN (``q_net``) trained off-policy from a
  circular replay buffer (``M_RL``) to best-respond to how everyone is
  currently playing;
* an **average-policy** network (``avg_net``) -- a classifier trained by
  supervised learning from a **reservoir** buffer (``M_SL``) of the agent's own
  past best-response actions, so it approximates the *average* of all best
  responses over training. This average policy is the one that converges toward
  equilibrium and is used at evaluation time.

**Anticipatory dynamics:** each episode a player follows the best-response
policy (epsilon-greedy over ``q_net``) with probability ``anticipatory`` and the
average policy otherwise. Only best-response actions are written to ``M_SL`` --
those are the behaviour the average policy learns to imitate.

In self-play here a single shared agent plays every seat (parameter sharing),
which suits the symmetric, multi-player game. Consumes the fixed observation /
action-mask interface from ``dlskull.encoder``.
"""

import random

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from dlskull.agent.base import Agent
from dlskull import encoder as enc

NEG_INF = -1e9  # finite sentinel for masking illegal actions (avoids nan in 0*-inf)

BEST_RESPONSE = "best_response"
AVERAGE_POLICY = "average_policy"


def _mlp(in_dim, hidden, out_dim):
    layers, last = [], in_dim
    for h in hidden:
        layers += [nn.Linear(last, h), nn.ReLU()]
        last = h
    layers.append(nn.Linear(last, out_dim))
    return nn.Sequential(*layers)


class ReservoirBuffer:
    """Uniform reservoir sample of (obs, action) best-response pairs (M_SL).

    Backed by preallocated arrays so a minibatch is a single fancy-index copy
    (no per-batch list-to-array conversion).
    """

    def __init__(self, capacity, obs_dim):
        self.capacity = capacity
        self.obs = np.zeros((capacity, obs_dim), dtype=np.float32)
        self.action = np.zeros(capacity, dtype=np.int64)
        self.size = 0
        self.n_seen = 0

    def add(self, obs, action):
        self.n_seen += 1
        if self.size < self.capacity:
            i = self.size
            self.size += 1
        else:
            j = random.randint(0, self.n_seen - 1)  # keep each seen item w.p. cap/n
            if j >= self.capacity:
                return
            i = j
        self.obs[i] = obs
        self.action[i] = action

    def sample(self, batch_size):
        idx = np.random.randint(0, self.size, size=batch_size)  # with replacement
        return self.obs[idx], self.action[idx]

    def __len__(self):
        return self.size


class ReplayBuffer:
    """Circular replay of DQN transitions (M_RL), backed by preallocated arrays."""

    def __init__(self, capacity, obs_dim, n_actions):
        self.capacity = capacity
        self.obs = np.zeros((capacity, obs_dim), dtype=np.float32)
        self.next_obs = np.zeros((capacity, obs_dim), dtype=np.float32)
        self.next_mask = np.zeros((capacity, n_actions), dtype=np.float32)
        self.action = np.zeros(capacity, dtype=np.int64)
        self.reward = np.zeros(capacity, dtype=np.float32)
        self.done = np.zeros(capacity, dtype=np.float32)
        self.pos = 0
        self.size = 0

    def add(self, obs, action, reward, next_obs, next_mask, done):
        i = self.pos
        self.obs[i] = obs
        self.action[i] = action
        self.reward[i] = reward
        self.next_obs[i] = next_obs
        self.next_mask[i] = next_mask
        self.done[i] = done
        self.pos = (i + 1) % self.capacity
        self.size = min(self.size + 1, self.capacity)

    def sample(self, batch_size):
        idx = np.random.randint(0, self.size, size=batch_size)  # with replacement
        return (self.obs[idx], self.action[idx], self.reward[idx],
                self.next_obs[idx], self.next_mask[idx], self.done[idx])

    def __len__(self):
        return self.size


class NFSP(Agent):
    def __init__(self, obs_dim=enc.OBS_DIM, n_actions=enc.ACTION_DIM,
                 hidden=(128, 128), device="cpu",
                 rl_lr=1e-3, sl_lr=1e-3, gamma=1.0, batch_size=128,
                 rl_capacity=200_000, sl_capacity=1_000_000,
                 target_update=1000, min_buffer=1000,
                 eps_start=0.10, eps_end=0.01, eps_decay_steps=200_000,
                 anticipatory=0.1, learn_every=1, seed=None):
        self.device = torch.device(device)
        self.n_actions = n_actions
        self.gamma = gamma
        self.batch_size = batch_size
        self.target_update = target_update
        self.min_buffer = min_buffer
        self.anticipatory = anticipatory
        self.learn_every = learn_every
        self.eps_start, self.eps_end, self.eps_decay_steps = eps_start, eps_end, eps_decay_steps
        if seed is not None:
            torch.manual_seed(seed)

        self.q_net = _mlp(obs_dim, hidden, n_actions).to(self.device)
        self.target_net = _mlp(obs_dim, hidden, n_actions).to(self.device)
        self.target_net.load_state_dict(self.q_net.state_dict())
        self.avg_net = _mlp(obs_dim, hidden, n_actions).to(self.device)

        self.rl_opt = torch.optim.Adam(self.q_net.parameters(), lr=rl_lr)
        self.sl_opt = torch.optim.Adam(self.avg_net.parameters(), lr=sl_lr)

        self.rl_buf = ReplayBuffer(rl_capacity, obs_dim, n_actions)
        self.sl_buf = ReservoirBuffer(sl_capacity, obs_dim)

        self.step_count = 0
        self.learn_steps = 0
        self.last_rl_loss = float("nan")
        self.last_sl_loss = float("nan")

    # ---------------------------------------------------------------- policy
    def sample_mode(self):
        return BEST_RESPONSE if random.random() < self.anticipatory else AVERAGE_POLICY

    def epsilon(self):
        frac = min(1.0, self.step_count / self.eps_decay_steps)
        return self.eps_start + frac * (self.eps_end - self.eps_start)

    def _tensor(self, obs):
        return torch.as_tensor(obs, dtype=torch.float32, device=self.device).unsqueeze(0)

    @torch.no_grad()
    def _act_best_response(self, obs, legal_mask):
        legal = [i for i, m in enumerate(legal_mask) if m]
        if random.random() < self.epsilon():
            return random.choice(legal)
        q = self.q_net(self._tensor(obs)).squeeze(0)
        return max(legal, key=lambda i: q[i].item())

    @torch.no_grad()
    def _act_average(self, obs, legal_mask):
        logits = self.avg_net(self._tensor(obs)).squeeze(0)
        mask = torch.as_tensor(legal_mask, dtype=torch.float32, device=self.device)
        probs = F.softmax(logits.masked_fill(mask < 0.5, NEG_INF), dim=-1).cpu().numpy()
        legal = [i for i, m in enumerate(legal_mask) if m]
        p = np.asarray([probs[i] for i in legal], dtype=np.float64)
        p = p / p.sum() if p.sum() > 0 else None
        return int(np.random.choice(legal, p=p))

    def act(self, obs, legal_mask, mode):
        self.step_count += 1
        if mode == BEST_RESPONSE:
            return self._act_best_response(obs, legal_mask)
        return self._act_average(obs, legal_mask)

    # --------------------------------------------------------------- storage
    def remember_rl(self, obs, action, reward, next_obs, next_mask, done):
        self.rl_buf.add(obs, action, reward, next_obs, next_mask, done)

    def remember_sl(self, obs, action):
        self.sl_buf.add(obs, action)

    # -------------------------------------------------------------- learning
    def learn(self):
        if len(self.rl_buf) < self.min_buffer or self.step_count % self.learn_every != 0:
            return
        self._learn_rl()
        if len(self.sl_buf) >= self.batch_size:
            self._learn_sl()
        self.learn_steps += 1
        if self.learn_steps % self.target_update == 0:
            self.target_net.load_state_dict(self.q_net.state_dict())

    def _learn_rl(self):
        obs, act, rew, nobs, nmask, done = self.rl_buf.sample(self.batch_size)
        obs = torch.as_tensor(obs, device=self.device)
        act = torch.as_tensor(act, device=self.device)
        rew = torch.as_tensor(rew, device=self.device)
        nobs = torch.as_tensor(nobs, device=self.device)
        nmask = torch.as_tensor(nmask, device=self.device)
        done = torch.as_tensor(done, device=self.device)

        q = self.q_net(obs).gather(1, act.unsqueeze(1)).squeeze(1)
        with torch.no_grad():
            nq = self.target_net(nobs).masked_fill(nmask < 0.5, NEG_INF)
            target = rew + (1.0 - done) * self.gamma * nq.max(dim=1).values
        loss = F.smooth_l1_loss(q, target)
        self.rl_opt.zero_grad()
        loss.backward()
        self.rl_opt.step()
        self.last_rl_loss = loss.item()

    def _learn_sl(self):
        obs, act = self.sl_buf.sample(self.batch_size)
        obs = torch.as_tensor(obs, device=self.device)
        act = torch.as_tensor(act, device=self.device)
        loss = F.cross_entropy(self.avg_net(obs), act)
        self.sl_opt.zero_grad()
        loss.backward()
        self.sl_opt.step()
        self.last_sl_loss = loss.item()

    # ------------------------------------------------ Agent eval interface
    @torch.no_grad()
    def select_move(self, game_state):
        """Greedy average-policy move -- NFSP's converged strategy."""
        obs = enc.encode(game_state)
        mask = enc.legal_action_mask(game_state)
        logits = self.avg_net(self._tensor(obs)).squeeze(0)
        m = torch.as_tensor(mask, dtype=torch.float32, device=self.device)
        idx = int(torch.argmax(logits.masked_fill(m < 0.5, NEG_INF)).item())
        return enc.decode_action(idx, game_state)

    # ------------------------------------------------------------ checkpoint
    def save(self, path):
        torch.save({
            "q_net": self.q_net.state_dict(),
            "avg_net": self.avg_net.state_dict(),
            "step_count": self.step_count,
        }, path)

    def load(self, path):
        ckpt = torch.load(path, map_location=self.device, weights_only=True)
        self.q_net.load_state_dict(ckpt["q_net"])
        self.target_net.load_state_dict(ckpt["q_net"])
        self.avg_net.load_state_dict(ckpt["avg_net"])
        self.step_count = ckpt.get("step_count", 0)
