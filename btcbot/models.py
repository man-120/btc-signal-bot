from typing import NamedTuple


class Candle(NamedTuple):
    ts: int      # زمان «شروع» کندل (ثانیه، UTC)
    o: float
    h: float
    l: float
    c: float
    v: float
