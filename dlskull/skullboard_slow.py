import copy
import random
from dlskull.skulltypes import GamePhase
from dlskull.skulltypes import Card

__all__ = [
    'Board',
    'GameState',
    'Move',
]

POINTS_TO_WIN = 2  # successful challenges needed to win the whole game

class IllegalMoveError(Exception):
    pass

class Chart():
    def __init__(self, table=True, default_hand=True, players=None):
        start = []
        if default_hand:
            start = [Card.skull, Card.rose, Card.rose, Card.rose]
        self.ordered = table
        if self.ordered:
            self._chart = {p : [] for p in players}
            self.chart_cards = 0
        else:
            self._chart = {p : start[:] for p in players}
            self.chart_cards = len(start)*len(self._chart)

    #adds a card to "player's" pile
    def add(self, player, card):
        self.chart_cards += 1
        self._chart[player].append(card)

    #removes the top card placed by "player"
    def remove(self, player, value = None):
        if value == None:
            assert self.ordered == True
            self.chart_cards -= 1    
            return self._chart[player].pop()
        else:
            assert self.ordered == False 
            self.chart_cards -= 1
            return self._chart[player].remove(value)

    def get_player(self, player):
        return self._chart[player]

    def get_num_players(self):
        return len(self._chart)

    def get_total_cards(self):
        return self.chart_cards

    def has_card(self, player, card):
        return card in self._chart[player]

    def get_player_cards(self, player):
        return len(self._chart[player])

    def __eq__(self, other):
        return isinstance(other, Chart) and \
            self._chart == other._chart and \
            self.chart_cards == other.chart_cards

    def __str__(self):
        return str(self._chart)

class Board():
    def __init__(self, players):
        self.players = players
        # Persistent per-game state: each player owns their discs and a score.
        self._inventory = {p: [Card.skull, Card.rose, Card.rose, Card.rose]
                           for p in players}
        self.points = {p: 0 for p in players}
        self.eliminated = set()
        self.winner = None
        self._start_round(players[0])

    def _start_round(self, starter):
        """Return every disc to its owner's hand and begin a fresh placing phase."""
        self._table = Chart(table=True, players=self.players)
        self._hands = Chart(table=False, default_hand=False, players=self.players)
        for p in self.players:
            self._hands._chart[p] = list(self._inventory[p])
        self._hands.chart_cards = sum(len(v) for v in self._inventory.values())
        self.passed = set(self.eliminated)  # eliminated players cannot bid
        self.phase = GamePhase.placing
        self._bets = {}
        self.chosen_cards = 0
        self.last_chosen = None
        self.top_bet = (None, -1)
        self.round_starter = starter

    def active_players(self):
        return [p for p in self.players if p not in self.eliminated]

    def everyone_placed(self):
        """True once every active player has at least one disc on the table."""
        return all(self._table.get_player_cards(p) >= 1 for p in self.active_players())

    def round_over(self):
        """True once the challenger has flipped a skull or met their bid."""
        if self.last_chosen is None:
            return False
        return self.last_chosen == Card.skull or self.all_cards_chosen()

    def resolve_round(self, challenger):
        """Apply a finished round's outcome, then start the next round or end
        the game."""
        if self.last_chosen == Card.skull:
            # Failure: the challenger loses one disc at random (identity hidden).
            self._lose_disc(challenger)
            if not self._inventory[challenger]:
                self.eliminated.add(challenger)
            active = self.active_players()
            if len(active) == 1:                 # last player standing wins
                self.winner = active[0]
                return
            starter = challenger if challenger not in self.eliminated \
                else self._next_active(challenger)
            self._start_round(starter)
        else:
            # Success: the challenger scores; POINTS_TO_WIN points wins the game.
            self.points[challenger] += 1
            if self.points[challenger] >= POINTS_TO_WIN:
                self.winner = challenger
                return
            self._start_round(challenger)

    def _lose_disc(self, player):
        inv = self._inventory[player]
        if inv:
            inv.pop(random.randrange(len(inv)))

    def _next_active(self, player):
        idx = self.players.index(player)
        n = len(self.players)
        for k in range(1, n + 1):
            cand = self.players[(idx + k) % n]
            if cand not in self.eliminated:
                return cand
        return player

    def get_table(self):
        return self._table
    
    def get_hand(self,player):
        return self._hands.get_player(player)

    def place_card(self, player, card):
        assert self.phase == GamePhase.placing
        assert self._hands.has_card(player, card)
        self._hands.remove(player,card) 
        self._table.add(player, card)

    def place_bet(self, player, bet):
        if self.phase == GamePhase.choice:
            return
        self.phase = GamePhase.betting
        if bet == -1:  # pass: drop out of bidding for the rest of this round
            self.passed.add(player)
        else:  # open or raise: must exceed the current highest bid
            assert bet > self.top_bet[1]
            self.top_bet = (player, bet)
            self._bets[player] = bet
        # Bidding ends when the maximum possible bid is reached (unbeatable) or
        # everyone else has passed, leaving a single contender as the challenger.
        contenders = self._table.get_num_players() - len(self.passed)
        if self.top_bet[1] >= self._table.get_total_cards() or contenders == 1:
            self.phase = self.phase.next  # -> choice
        
    def choose_card(self, start_player, dest_player):
        # The challenger may flip their own stack as well as opponents'; a bid
        # can legally cover every placed card, so self-flips must be allowed.
        assert self._table.get_player_cards(dest_player) > 0
        card = self._table.remove(dest_player)
        self.chosen_cards += 1
        self.last_chosen = card
        return card

    def all_cards_chosen(self):
        assert self.phase == GamePhase.choice
        # top_bet is a (player, amount) tuple; compare against the amount.
        return self.chosen_cards == self.top_bet[1]


    def has_card(self, player, card):
        return self._hands.has_card(player, card)

    def __eq__(self, other):
        return isinstance(other, Board) and \
            self._table == other._table and \
            self._hands == other._hands


class Move():
    def __init__(self, place=None, bet=None, choice=None, is_pass=False):
        assert (place is not None) ^ (bet is not None) ^ (choice is not None) ^ is_pass
        self.place = place
        self.bet = bet 
        self.choice = choice
        self.is_pass = is_pass
        self.is_choice = (choice is not None)

    @classmethod
    def pass_bet(cls):  
        return Move(is_pass=True)


class GameState():
    def __init__(self, board, cur_player, previous, move, players=None):
        assert (type(players) is list or players is None) 
        assert not (players is None and previous is None)
        self.board = board
        if players is None:
            self.players = previous.players
        else: 
            self.players = players
        assert len(self.players) > 0
        self._cur_player_index = cur_player
        self.previous_state = previous
        self.last_move = move

    @classmethod
    def new_game(cls, bots):
        board = Board(bots)
        return GameState(board, 0, None, None, bots)
    
    def get_cur_player(self):
        return self.players[self._cur_player_index]

    # get the next living player after self.get_cur_player()
    def get_next_player(self, use_index=False):
        n = len(self.players)
        index = (self._cur_player_index + 1) % n
        for _ in range(n):
            if self.players[index] not in self.board.eliminated:
                break
            index = (index + 1) % n
        if use_index:
            return index
        return self.players[index]

    def apply_move(self, move):
        next_board = copy.deepcopy(self.board)
        if move.place:
            next_board.place_card(self.get_cur_player(), move.place)
        elif move.bet:
            next_board.place_bet(self.get_cur_player(), move.bet)
        elif move.choice:
            next_board.choose_card(self.get_cur_player(), move.choice)
            # A flip may end the round: score it, then start the next round or
            # end the game.
            if next_board.round_over():
                next_board.resolve_round(self.get_cur_player())
        elif move.is_pass:
            next_board.place_bet(self.get_cur_player(), -1)

        # Whose turn is next depends on the resulting phase:
        #  - game over:  turn is irrelevant;
        #  - new round:  the round's starter leads (a resolved choice move);
        #  - choice:     only the challenger flips, so hold the turn on them;
        #  - betting:    skip players who have already passed;
        #  - placing:    rotate to the next living seat.
        if next_board.winner is not None:
            next_index = self._cur_player_index
        elif move.choice and next_board.phase == GamePhase.placing:
            next_index = self.players.index(next_board.round_starter)
        elif next_board.phase == GamePhase.choice:
            next_index = self.players.index(next_board.top_bet[0])
        elif next_board.phase == GamePhase.betting:
            next_index = self._next_bidding_index(next_board)
        else:
            next_index = self.get_next_player(use_index=True)
        return GameState(next_board, next_index, self, move)

    def _next_bidding_index(self, board):
        """Index of the next player who has not yet passed (wrapping)."""
        n = len(self.players)
        i = (self._cur_player_index + 1) % n
        for _ in range(n):
            if self.players[i] not in board.passed:
                return i
            i = (i + 1) % n
        return self._cur_player_index

    def is_over(self):
        """The game ends when someone reaches POINTS_TO_WIN or is last standing."""
        return self.board.winner is not None

    def winner(self):
        return self.board.winner

    def returns(self):
        """Zero-sum terminal utility per player: winner +1, losers share -1."""
        winner = self.board.winner
        if winner is None:
            return {p: 0.0 for p in self.players}
        loser_share = -1.0 / (len(self.players) - 1)
        return {p: (1.0 if p == winner else loser_share) for p in self.players}

    def is_valid_move(self,move):
        if self.is_over():
            return False
        if move.is_pass and self.board.phase != GamePhase.placing:
            return True
        if move.place is not None:
            return self.board.phase == GamePhase.placing and \
                self.board.has_card(self.get_cur_player(), move.place)               
        if move.bet is not None:
            return (self.board.phase == GamePhase.betting and \
                move.bet > 0 and \
                move.bet <= self.board._table.get_total_cards() and \
                move.bet > self.board.top_bet[1]) or \
                (self.board.phase == GamePhase.placing and \
                move.bet > 0 and \
                self.board.everyone_placed() and \
                move.bet <= self.board._table.get_total_cards() )
        if move.choice is not None:
            # Only the challenger flips, and only from a stack that has cards.
            if self.board.phase != GamePhase.choice or \
                    self.board.top_bet[0] != self.get_cur_player() or \
                    self.board._table.get_player_cards(move.choice) <= 0:
                return False
            # Own-first rule: you must flip all of your own discs before any
            # opponent's, so while your stack is non-empty the only legal target
            # is yourself.
            own_remaining = self.board._table.get_player_cards(self.get_cur_player())
            if own_remaining > 0:
                return move.choice == self.get_cur_player()
            return True
        return False

    def legal_moves(self):
        moves = []
        #place
        for card_type in Card:
            move = Move(place=card_type)
            if self.is_valid_move(move):
                moves.append(move)
        #bet
        for i in range(1,self.board._table.get_total_cards() + 1):
            move = Move(bet=i)
            if self.is_valid_move(move):
                moves.append(move)
        #pass during betting
        if self.is_valid_move(Move.pass_bet()) and self.board.phase == GamePhase.betting:
            moves.append(Move.pass_bet())
        #choice
        for user in self.players:
            move = Move(choice=user)
            if self.is_valid_move(move):
                moves.append(move)
        return moves