from collections import namedtuple


class RoundResult(namedtuple("RoundResult", "challenger succeeded bid")):
    """Outcome of a single finished round of Skull."""

    def __str__(self):
        outcome = "won" if self.succeeded else "lost"
        return "%s %s the challenge (bid %d)" % (self.challenger, outcome, self.bid)


def compute_round_result(game_state):
    """Summarise a finished round; returns None if it is not over yet."""
    if not game_state.is_over():
        return None
    return RoundResult(
        challenger=game_state.challenger(),
        succeeded=game_state.challenge_succeeded(),
        bid=game_state.board.top_bet[1],
    )
