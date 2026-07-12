from collections import namedtuple


class GameResult(namedtuple("GameResult", "winner points")):
    """Outcome of a finished game of Skull."""

    def __str__(self):
        scores = ", ".join("%s:%d" % (p, s) for p, s in self.points.items())
        return "%s wins the game (points -> %s)" % (self.winner, scores)


def compute_game_result(game_state):
    """Summarise a finished game; returns None if it is not over yet."""
    if not game_state.is_over():
        return None
    return GameResult(
        winner=game_state.board.winner,
        points=dict(game_state.board.points),
    )
