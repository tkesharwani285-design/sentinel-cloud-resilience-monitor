"""Circuit breaker for Provider A. Sentinel decides A's traffic share and Nginx reads it from a file.

Sentinel writes the share to a file and Nginx reads it on each request (nginx/breaker.js).
closed: A gets 100%. A failed health check trips it to open: A gets 0%.
After HEALTHY passing checks in a row it is recovering: A gets 10%, then 50%, then 100% (closed).
Any failed check while recovering trips it again.
"""
import os

HEALTHY = 3        # passing checks needed before A gets any traffic again
STEPS = (10, 50)   # A's share (%) while recovering
HOLD = 5           # passing checks spent on each step


class Breaker:
    def __init__(self):
        self.state, self.share, self.good = "closed", 100, 0

    def update(self, up):
        """Feed one health-check result (once per second). Returns A's share in percent."""
        if not up:
            self.state, self.share, self.good = "open", 0, 0
        elif self.state == "open":
            self.good += 1
            if self.good >= HEALTHY:
                self.state, self.share, self.good = "recovering", STEPS[0], 0
        elif self.state == "recovering":
            self.good += 1
            if self.good >= HOLD:
                later = [s for s in STEPS if s > self.share]
                self.good = 0
                if later:
                    self.share = later[0]
                else:
                    self.state, self.share = "closed", 100
        return self.share


def write(path, share):
    """Replace the file in one step, so Nginx never reads half of it."""
    with open(path + ".tmp", "w") as f:
        f.write(str(share))
    os.replace(path + ".tmp", path)
