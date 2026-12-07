"""World clock: day/night cycle, calendar, seasons.

One in-game day lasts DAY_SECONDS real seconds at time scale 1.  A month has
3 days and a year 12 months, so seasons turn every 9 days.  The present day of
a new world is spring of the year 2020 (the history simulation runs from 1500).
"""
import math

DAY_SECONDS = 1200.0          # 20 real minutes per day
DAYS_PER_MONTH = 3
MONTHS = ["Thawmoon", "Seedmoon", "Bloommoon", "Suncrest", "Highsun", "Emberfall", "Harvestide", "Rustleaf", "Frostfall",
          "Deepwinter", "Longnight", "Icebreak"]
SEASONS = ["spring", "summer", "autumn", "winter"]
# months 0-2 spring, 3-5 summer, 6-8 autumn, 9-11 winter
START_YEAR = 2020


class Clock:
    def __init__(self, t=0.0):
        self.t = float(t)            # total in-game seconds since the start (day 0 at 06:00)
        self.scale = 1.0             # time multiplier set by the admin
        self.paused = False
        self.daylight_paused = False  # unused flag kept for compatibility
        self.bright_night = False
        self.season_lock = None      # index 0..3 when seasons are frozen
        self.season_override = None  # admin-set current season (without locking)

    # -- derived quantities --------------------------------------------------
    @property
    def day_float(self):
        return self.t / DAY_SECONDS + 0.25  # start at 06:00

    @property
    def day(self):
        return int(self.day_float)

    @property
    def time_of_day(self):
        """0..1, 0 = midnight, 0.5 = noon."""
        return self.day_float % 1.0

    @property
    def hour(self):
        return self.time_of_day * 24.0

    @property
    def month_index(self):
        return (self.day // DAYS_PER_MONTH) % 12

    @property
    def year(self):
        return START_YEAR + self.day // (DAYS_PER_MONTH * 12)

    @property
    def season_index(self):
        if self.season_lock is not None:
            return self.season_lock
        base = self.month_index // 3
        if self.season_override is not None:
            return self.season_override
        return base

    @property
    def season(self):
        return SEASONS[self.season_index]

    @property
    def season_progress(self):
        """0..1 progress through the current season (constant when locked)."""
        if self.season_lock is not None:
            return 0.5
        days_in = (self.day % (DAYS_PER_MONTH * 3)) + self.time_of_day
        return days_in / float(DAYS_PER_MONTH * 3)

    def years_since(self, t0):
        return (self.t - t0) / (DAY_SECONDS * DAYS_PER_MONTH * 12)

    @staticmethod
    def years_to_seconds(years):
        return years * DAY_SECONDS * DAYS_PER_MONTH * 12

    @staticmethod
    def months_to_seconds(months):
        return months * DAY_SECONDS * DAYS_PER_MONTH

    def sun(self):
        """Sun elevation factor -1..1 and azimuth angle."""
        a = (self.time_of_day - 0.25) * math.tau
        return math.sin(a), a

    def daylight(self):
        """0 (night) .. 1 (day) ambient light factor."""
        s, _ = self.sun()
        v = max(0.0, min(1.0, (s + 0.12) / 0.4))
        if self.bright_night:
            v = max(v, 0.78)
        return v

    def is_night(self):
        return self.sun()[0] < -0.05

    def advance(self, dt):
        if not self.paused:
            self.t += dt * self.scale

    def label(self):
        h = self.hour
        return "%s %d, Year %d - %02d:%02d (%s)" % (MONTHS[self.month_index], self.day % DAYS_PER_MONTH + 1, self.year,
                                                  int(h), int((h % 1) * 60), self.season)

    def to_json(self):
        return {"t": self.t, "scale": self.scale, "paused": self.paused, "bright_night": self.bright_night,
                "season_lock": self.season_lock, "season_override": self.season_override}

    @classmethod
    def from_json(cls, d):
        c = cls(d.get("t", 0.0))
        c.scale = d.get("scale", 1.0)
        c.paused = d.get("paused", False)
        c.bright_night = d.get("bright_night", False)
        c.season_lock = d.get("season_lock")
        c.season_override = d.get("season_override")
        return c

    def state(self):
        s, az = self.sun()
        return {"t": round(self.t, 2), "tod": round(self.time_of_day, 5), "day": self.day, "month": MONTHS[self.month_index],
                "year": self.year, "season": self.season, "season_i": self.season_index, "season_p": round(self.season_progress, 3),
                "sun": round(s, 4), "light": round(self.daylight(), 3), "bright_night": self.bright_night, "scale": self.scale,
                "paused": self.paused, "label": self.label(), "season_lock": self.season_lock}
