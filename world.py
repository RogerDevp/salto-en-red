"""Reglas compartidas. La simulación autoritativa vive en el servidor."""
WIDTH, HEIGHT = 1000, 640
PLAYER_W, PLAYER_H = 30, 40
SPEED, GRAVITY, JUMP = 270, 1500, -590
DEFAULT_MAX_PLAYERS = 8
SPAWNS = [(20 + i * 40, 520) for i in range(DEFAULT_MAX_PLAYERS)]
PLATFORMS = [
    (0, 600, 360, 40), (440, 600, 560, 40),
    (160, 490, 160, 20), (360, 405, 140, 20),
    (120, 310, 130, 20), (560, 325, 150, 20),
    (760, 240, 170, 20), (780, 455, 130, 20),
]
COINS = [(210, 460), (420, 375), (180, 280), (625, 295),
         (835, 210), (840, 425), (530, 570), (920, 570)]
GOAL = (895, 160, 28, 80)


def overlaps(a, b):
    x, y, w, h = a
    bx, by, bw, bh = b
    return x < bx + bw and x + w > bx and y < by + bh and y + h > by


class World:
    def __init__(self):
        self.players = {}
        self.coins = set(range(len(COINS)))
        self.winner = None
        self.tick = 0

    def add(self, pid):
        x, y = SPAWNS[pid % len(SPAWNS)]
        self.players[pid] = dict(id=pid, x=x, y=y, vy=0, grounded=False,
                                 score=0, deaths=0, jump_held=False)

    def reset(self):
        ids = list(self.players)
        self.coins = set(range(len(COINS)))
        self.winner = None
        for pid in ids:
            self.add(pid)

    def step(self, inputs, dt):
        self.tick += 1
        if self.winner is not None:
            return
        for pid, p in self.players.items():
            keys = inputs.get(pid, {})
            dx = (int(keys.get('right', False)) - int(keys.get('left', False))) * SPEED * dt
            p['x'] = max(0, min(WIDTH - PLAYER_W, p['x'] + dx))
            for block in PLATFORMS:
                if overlaps((p['x'], p['y'], PLAYER_W, PLAYER_H), block):
                    if dx > 0:
                        p['x'] = block[0] - PLAYER_W
                    elif dx < 0:
                        p['x'] = block[0] + block[2]
            jump = keys.get('jump', False)
            if jump and not p['jump_held'] and p['grounded']:
                p['vy'] = JUMP
            p['jump_held'] = jump
            p['vy'] += GRAVITY * dt
            p['y'] += p['vy'] * dt
            p['grounded'] = False
            for block in PLATFORMS:
                if overlaps((p['x'], p['y'], PLAYER_W, PLAYER_H), block):
                    if p['vy'] > 0:
                        p['y'] = block[1] - PLAYER_H
                        p['grounded'] = True
                    elif p['vy'] < 0:
                        p['y'] = block[1] + block[3]
                    p['vy'] = 0
            if p['y'] > HEIGHT + 80:
                p['x'], p['y'] = SPAWNS[pid % len(SPAWNS)]
                p['vy'] = 0
                p['deaths'] += 1
            rect = (p['x'], p['y'], PLAYER_W, PLAYER_H)
            for coin in list(self.coins):
                cx, cy = COINS[coin]
                if overlaps(rect, (cx - 12, cy - 12, 24, 24)):
                    self.coins.remove(coin)
                    p['score'] += 1
            if overlaps(rect, GOAL):
                self.winner = pid
                break

    def snapshot(self):
        return dict(type='state',
                    players=[self.players[pid] for pid in sorted(self.players)],
                    coins=sorted(self.coins), winner=self.winner, tick=self.tick)
