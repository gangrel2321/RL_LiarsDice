from __future__ import print_function
# tag::bot_vs_bot[]
from dlskull import agent
from dlskull import skullboard_slow
from dlskull import skulltypes
from dlskull.scoring import compute_round_result
from dlskull.utils import print_table, print_move, clear_screen
import time


def main():
    bots = {
        "anne": agent.naive.RandomBot(),
        "bill": agent.naive.RandomBot(),
        "charlie": agent.naive.RandomBot()
    }
    players = list(bots.keys())
    game = skullboard_slow.GameState.new_game(players)
    while not game.is_over():
        time.sleep(1)
        #clear_screen()
        cur = game.get_cur_player()
        bot_move = bots[cur].select_move(game)
        print_table(cur, game.board)
        print_move(cur, bot_move)
        game = game.apply_move(bot_move)
    print(compute_round_result(game))
    

if __name__ == '__main__':
    main()
