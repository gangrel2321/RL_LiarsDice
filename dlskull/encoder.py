"""Infoset encoder for Skull.

Turns a ``GameState`` into what the *acting* player legally observes: a fixed
length observation vector plus a legal-action mask over a fixed action index.
The same encoding works for any seat and any player count (2-6), so a single
shared policy network can play every position.

Two guarantees:

* Hidden information stays hidden -- for opponents only public quantities are
  exposed (how many discs they own and have placed, their score, whether they
  have passed / hold the top bid). The rose/skull identity of an opponent's
  face-down discs is never read.
* Fixed shapes -- observations are ``OBS_DIM`` long and masks are
  ``ACTION_DIM`` long regardless of player count; absent seats are zero-padded.

Both outputs are plain Python lists so this module needs no numpy/torch; wrap
them with ``np.asarray`` / ``torch.tensor`` at the network boundary.
"""

from dlskull.skulltypes import GamePhase, Card
from dlskull.skullboard_slow import Move, POINTS_TO_WIN

MAX_PLAYERS = 6
MAX_DISCS = 4                       # discs a player starts with (3 roses + 1 skull)
MAX_TOTAL = MAX_PLAYERS * MAX_DISCS  # 24: largest possible table size / bid

# ----- observation layout -------------------------------------------------
# 3 phase one-hot + 2 my-hand + 2 my-stack + 2 counts + 3 bidding + 3 challenge
_GLOBAL_FEATURES = 3 + 2 + 2 + 2 + 3 + 3
_PER_PLAYER_FEATURES = 8
OBS_DIM = _GLOBAL_FEATURES + _PER_PLAYER_FEATURES * MAX_PLAYERS  # 63

# ----- action index layout ------------------------------------------------
PLACE_ROSE = 0
PLACE_SKULL = 1
BID_BASE = 2                        # BID k -> BID_BASE + (k - 1), k in 1..MAX_TOTAL
PASS = BID_BASE + MAX_TOTAL         # 26
FLIP_BASE = PASS + 1               # FLIP rel r -> FLIP_BASE + r, r in 0..MAX_PLAYERS-1
ACTION_DIM = FLIP_BASE + MAX_PLAYERS  # 33


def encode(game):
    """Return the acting player's observation vector (length ``OBS_DIM``)."""
    b = game.board
    players = game.players
    n = len(players)
    me = game.get_cur_player()
    me_idx = players.index(me)

    feats = []
    # --- phase one-hot ---
    feats += [float(b.phase == GamePhase.placing),
              float(b.phase == GamePhase.betting),
              float(b.phase == GamePhase.choice)]
    # --- my own hand (private, I know it) ---
    my_hand = b._hands.get_player(me)
    feats.append(sum(1 for c in my_hand if c == Card.rose) / 3.0)
    feats.append(sum(1 for c in my_hand if c == Card.skull) / 1.0)
    # --- my own stack (I placed these, so I know their faces) ---
    my_stack = b._table.get_player(me)
    feats.append(sum(1 for c in my_stack if c == Card.rose) / MAX_DISCS)
    feats.append(sum(1 for c in my_stack if c == Card.skull) / MAX_DISCS)
    # --- table-wide counts ---
    feats.append(len(b.active_players()) / MAX_PLAYERS)
    feats.append(b._table.get_total_cards() / MAX_TOTAL)
    # --- bidding state ---
    bid_amt = b.top_bet[1] if b.top_bet[1] > 0 else 0
    feats.append(float(bid_amt > 0))
    feats.append(bid_amt / MAX_TOTAL)
    feats.append(float(b.top_bet[0] == me))
    # --- challenge progress ---
    in_challenge = b.phase == GamePhase.choice
    feats.append(b.chosen_cards / MAX_TOTAL)
    remaining = max(0, bid_amt - b.chosen_cards) if in_challenge else 0
    feats.append(remaining / MAX_TOTAL)
    feats.append(float(in_challenge and b.top_bet[0] == me))

    # --- per-player block, egocentric (seat 0 == me, then clockwise) ---
    for r in range(MAX_PLAYERS):
        if r < n:
            p = players[(me_idx + r) % n]
            feats.append(1.0)                                   # seat present
            feats.append(float(p == me))
            feats.append(float(p in b.eliminated))
            feats.append(len(b._inventory[p]) / MAX_DISCS)      # owned count (public)
            feats.append(b._table.get_player_cards(p) / MAX_DISCS)  # placed count (public)
            feats.append(b.points[p] / POINTS_TO_WIN)
            feats.append(float(p in b.passed))
            feats.append(float(b.top_bet[0] == p))
        else:
            feats += [0.0] * _PER_PLAYER_FEATURES

    assert len(feats) == OBS_DIM, (len(feats), OBS_DIM)
    return feats


def action_index(move, game):
    """Map a ``Move`` to its fixed action index."""
    if move.place is not None:
        return PLACE_ROSE if move.place == Card.rose else PLACE_SKULL
    if move.bet is not None:
        return BID_BASE + (move.bet - 1)
    if move.is_pass:
        return PASS
    # choice: encode the target as a clockwise offset from me (0 == self-flip)
    players = game.players
    me_idx = players.index(game.get_cur_player())
    r = (players.index(move.choice) - me_idx) % len(players)
    return FLIP_BASE + r


def decode_action(index, game):
    """Map a fixed action index back to a concrete ``Move`` for this state."""
    if index == PLACE_ROSE:
        return Move(place=Card.rose)
    if index == PLACE_SKULL:
        return Move(place=Card.skull)
    if BID_BASE <= index < BID_BASE + MAX_TOTAL:
        return Move(bet=index - BID_BASE + 1)
    if index == PASS:
        return Move.pass_bet()
    r = index - FLIP_BASE
    players = game.players
    me_idx = players.index(game.get_cur_player())
    target = players[(me_idx + r) % len(players)]
    return Move(choice=target)


def legal_action_mask(game):
    """Return a length-``ACTION_DIM`` 0/1 list marking legal action indices."""
    mask = [0] * ACTION_DIM
    for mv in game.legal_moves():
        mask[action_index(mv, game)] = 1
    return mask
