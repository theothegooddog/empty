#!/usr/bin/env python3
"""Make random Uno game transcripts in the shorthand notation.

    python3 uno_transcript.py                  one game, 3 players
    python3 uno_transcript.py -n 4 --explain   4 players, with a move-by-move table
    python3 uno_transcript.py --games 5        five games
    python3 uno_transcript.py --seed 7         the same game every time

Notation
    r5 y0 g9 b2     number cards: colour letter + number
    rs gs ys bs     skip
    rr gr yr br     reverse (with 2 players it works like a skip)
    r+2             pick up 2
    wr wy wg wb     wild, changed to red / yellow / green / blue
    w+4r            wild pick up 4, changed to red
    p               picks up a card and can't play it
    (p r1)          picks up a card and plays it straight away
    (y7 g7)         one player plays several cards of the same kind in one turn
    b9u             the player calls uno
    b1!u            someone calls uno on them first, so they pick up 2
    A space means it's the next player's turn. Pick-ups from +2 and +4 are not
    written: the player who takes them picks them up and then has their turn
    as normal. In "r+2 r+2 r4", A picks up 4 and then plays r4.

House rules the generator plays by
    - +2 can be stacked on +2, and wild +4 on either; +2 can't go on a wild +4.
    - If you can't play, you pick up one card. If it fits, you usually play it
      straight away, written (p r1); if not, your turn ends, written p.
    - Several cards of the same number or kind can go down together in brackets.
    - A +2 or +4 written straight after another is always a stack, so a player
      who has just picked up a stack doesn't then play one that could stack.

The first line printed is a comment giving the number of players and the first
card turned over. The --explain table is printed as comments too, so the whole
output can be pasted into the animator.
"""

import argparse
import json
import random
import string
import sys

COLORS = "rygb"
NAMES = {"r": "red", "y": "yellow", "g": "green", "b": "blue"}


def new_deck():
    deck = []
    for c in COLORS:
        deck.append(c + "0")
        for _ in range(2):
            deck += [c + str(n) for n in range(1, 10)]
            deck += [c + "s", c + "r", c + "+2"]
    deck += ["w"] * 4 + ["w+4"] * 4
    return deck


def is_wild(card):
    return card.startswith("w")


def rank(card):
    """What a card matches on besides colour: '7', 's', 'r', '+2', 'w' or 'w+4'."""
    return card if is_wild(card) else card[1:]


def draw_amount(card):
    return int(card.split("+")[1]) if "+" in card else 0


def can_stack(card, top_rank):
    """Can this card carry on a pick-up stack whose top card has rank top_rank?"""
    if not draw_amount(card):
        return False
    if is_wild(card):
        return True
    return not top_rank.startswith("w")


def describe(card):
    """Plain words for a card as written in a transcript, such as 'w+4r'."""
    if card.startswith("w+"):
        return f"wild +{card[2:-1]}, changed to {NAMES[card[-1]]}"
    if card.startswith("w"):
        return f"wild, changed to {NAMES[card[1]]}"
    color, r = NAMES[card[0]], card[1:]
    if r == "s":
        return f"{color} skip"
    if r == "r":
        return f"{color} reverse"
    return f"{color} {r}"


class Stalled(Exception):
    """The game ran out of cards to pick up, or went on far too long."""


class Game:
    def __init__(self, players, rng, call=0.75, catch=0.6, stack=0.85, together=0.7, play_drawn=0.9):
        self.n = players
        self.rng = rng
        self.call, self.catch, self.stack, self.together = call, catch, stack, together
        self.play_drawn = play_drawn
        self.names = string.ascii_uppercase[:players]
        self.deck = new_deck()
        rng.shuffle(self.deck)
        self.hands = [[self.deck.pop() for _ in range(7)] for _ in range(players)]
        # The first card turned over is always a number card.
        i = max(i for i, c in enumerate(self.deck) if not is_wild(c) and c[1:].isdigit())
        self.start = self.deck.pop(i)
        self.discard = [self.start]
        self.color = self.start[0]
        self.top = rank(self.start)
        self.cur = 0
        self.dir = 1
        self.pending = 0
        self.just_took = False
        self.winner = None
        self.tokens = []
        self.rows = []

    # --- helpers -----------------------------------------------------------

    def draw(self, who, k):
        for _ in range(k):
            if not self.deck:
                top = self.discard.pop()
                self.deck, self.discard = self.discard, [top]
                self.rng.shuffle(self.deck)
            if not self.deck:
                raise Stalled
            self.hands[who].append(self.deck.pop())

    def playable(self, card):
        return is_wild(card) or card[0] == self.color or rank(card) == self.top

    def favourite(self, hand):
        counts = {c: 0 for c in COLORS}
        for card in hand:
            if not is_wild(card):
                counts[card[0]] += 1
        best = max(counts.values())
        return self.rng.choice([c for c in COLORS if counts[c] == best])

    def after(self, k):
        return (self.cur + self.dir * k) % self.n

    def advance(self, skips=0):
        self.cur = self.after(1 + min(skips, self.n - 1))

    def row(self, token, who, what):
        if token:
            self.tokens.append(token)
        self.rows.append((len(self.tokens) if token else None, self.names[who], token, what,
                          [len(h) for h in self.hands]))

    # --- a turn ------------------------------------------------------------

    def turn(self):
        hand = self.hands[self.cur]
        if self.pending:
            options = [c for c in hand if can_stack(c, self.top)]
            if options and self.rng.random() < self.stack:
                self.play(self.rng.choice(options))
                return
            who, k = self.cur, self.pending
            self.draw(who, k)
            self.pending = 0
            self.just_took = True
            self.row("", who, f"picks up {k} (not written), then has their turn")
            # No return: the same player now has a normal turn.

        options = [c for c in hand if self.playable(c)]
        if self.just_took:
            # Written straight after a pick-up card, this would read as a stack.
            options = [c for c in options if not can_stack(c, self.top)]
        if not options:
            who = self.cur
            self.draw(who, 1)
            # A card that fits can go straight down. "(p ..." can't be read as a stack.
            drawn = hand[-1]
            if self.playable(drawn) and self.rng.random() < self.play_drawn:
                self.play(drawn, drew=True)
                return
            self.just_took = False
            self.row("p", who, "picks up a card")
            self.advance()
            return
        plain = [c for c in options if not is_wild(c)]
        pool = plain if plain and self.rng.random() < 0.85 else options
        self.play(self.rng.choice(pool))

    def play(self, first, drew=False):
        who, hand = self.cur, self.hands[self.cur]
        hand.remove(first)
        group = [first]
        if not is_wild(first):
            same = [c for c in hand if rank(c) == rank(first)]
            if same and self.rng.random() < self.together:
                for c in self.rng.sample(same, self.rng.randint(1, len(same))):
                    hand.remove(c)
                    group.append(c)
            # Finish on the colour this player holds most of.
            fav = self.favourite(hand)
            group[1:] = sorted(group[1:], key=lambda c: c[0] == fav)

        written, skips, notes = [], 0, []
        for card in group:
            self.discard.append(card)
            self.color = self.favourite(hand) if is_wild(card) else card[0]
            written.append(card + self.color if is_wild(card) else card)
            self.top = rank(card)
            if self.top == "s" or (self.top == "r" and self.n == 2):
                skips += 1
            elif self.top == "r":
                self.dir = -self.dir
            self.pending += draw_amount(card)

        what = " and ".join(describe(c) for c in written)
        if drew:
            token = "(p " + " ".join(written) + ")"
            what = "picks up a card and plays " + what
        else:
            token = written[0] if len(written) == 1 else "(" + " ".join(written) + ")"
        if self.pending:
            notes.append(f"{self.pending} to pick up")
        if self.top == "r" and self.n > 2:
            notes.append("direction flips")
        if skips and not self.pending:
            skipped = [self.names[self.after(k)] for k in range(1, min(skips, self.n - 1) + 1)]
            notes.append(" and ".join(skipped) + " skipped")

        if not hand:
            self.winner = who
            notes.append("WINS")
        elif len(hand) == 1:
            if self.rng.random() < self.call:
                token += "u"
                notes.append("calls uno")
            elif self.rng.random() < self.catch:
                token += "!u"
                self.draw(who, 2)
                notes.append("forgot uno, got caught, picks up 2")
        self.just_took = False
        self.row(token, who, "; ".join([what] + notes))
        if self.winner is None:
            self.advance(skips)

    def run(self, max_rows=4000):
        while self.winner is None:
            if len(self.rows) > max_rows:
                raise Stalled
            self.turn()
        return " ".join(self.tokens)


def new_game(players, rng):
    while True:
        game = Game(players, rng)
        try:
            game.run()
            return game
        except Stalled:
            continue


def explain(game):
    """Print a move-by-move table. Its lines start with '#' so the whole output can be pasted."""
    width = max(len(t) for _, _, t, _, _ in game.rows) + 2
    head = " ".join(f"{n:>2}" for n in game.names)
    print(f"#\n#   #  who  {'move':<{width}}{'what happens':<52}cards {head}")
    for i, who, token, what, counts in game.rows:
        num = f"{i:>3}" if i else "   "
        cards = " ".join(f"{c:>2}" for c in counts)
        print(f"# {num}  {who:<3}  {token or '·':<{width}}{what:<52}      {cards}")


def main():
    ap = argparse.ArgumentParser(description="Make random Uno transcripts in the shorthand notation.")
    ap.add_argument("-n", "--players", type=int, default=3, help="2 to 10 players (default 3)")
    ap.add_argument("--games", type=int, default=1, help="how many games to make")
    ap.add_argument("--seed", type=int, help="make the same games every time")
    ap.add_argument("--explain", action="store_true", help="print a move-by-move table too")
    ap.add_argument("--json", action="store_true", help="print one JSON object per game")
    args = ap.parse_args()
    if not 2 <= args.players <= 10:
        ap.error("players must be from 2 to 10")

    rng = random.Random(args.seed)
    for g in range(args.games):
        game = new_game(args.players, rng)
        transcript = " ".join(game.tokens)
        if args.json:
            print(json.dumps({
                "players": game.n,
                "start": game.start,
                "transcript": transcript,
                "winner": game.names[game.winner],
                "cards": [len(h) for h in game.hands],
            }))
            continue
        if g:
            print()
        print(f"# players {game.n}, first card {game.start}")
        print(transcript)
        if args.explain:
            explain(game)


if __name__ == "__main__":
    sys.exit(main())
