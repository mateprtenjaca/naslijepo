"""Pokretanje: python test_visits.py"""
from datetime import datetime

from main import ZAGREB, count_visit

t = datetime(2026, 12, 25, 23, 0, tzinfo=ZAGREB).timestamp()
assert count_visit("a", t) == {"active": 1, "today": 1}
assert count_visit("a", t + 30) == {"active": 1, "today": 1}  # ista osoba, isti posjet
assert count_visit("b", t + 60) == {"active": 2, "today": 2}
assert count_visit("b", t + 200) == {"active": 1, "today": 2}  # a je otišao
assert count_visit("a", t + 1900) == {"active": 1, "today": 3}  # povratak nakon stanke
assert count_visit("c", t + 3700) == {"active": 1, "today": 1}  # poslije ponoći kreće od nule
print("ok")
