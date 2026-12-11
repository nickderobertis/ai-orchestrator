"""Word lists and identifier forms for synthetic patient records.

Taken from the `spike-detector-comparison` spike's `generate.py`, so `tests/phi_domain`'s
exports are grown from the same generator the detector measurements were taken on.
Every value comes from these lists and a seeded RNG; nothing is read from any record.
Nothing here is real health data.
"""

from __future__ import annotations

import random
from typing import Literal, NamedTuple

FIRST = [
    "Maria",
    "James",
    "Aaliyah",
    "Wei",
    "Priya",
    "Tomasz",
    "Ngozi",
    "Diego",
    "Hannah",
    "Kenji",
    "Fatima",
    "Oluwaseun",
    "Ingrid",
    "Rahul",
    "Beatriz",
    "Dmitri",
    "Siobhan",
    "Mateo",
    "Leilani",
    "Yusuf",
    "Carmen",
    "Elliot",
    "Anneliese",
    "Kwame",
    "Rosalind",
    "Thanh",
    "Gabriela",
    "Arjun",
    "Margit",
    "Desmond",
]
LAST = [
    "Okonkwo",
    "Hartley",
    "Vasquez",
    "Lindqvist",
    "Nakamura",
    "Brennan",
    "Abernathy",
    "Kowalczyk",
    "Ferreira",
    "Haddad",
    "Mbeki",
    "Castellanos",
    "Whitfield",
    "Oyelaran",
    "Sorensen",
    "Delacroix",
    "Pemberton",
    "Iwasaki",
    "Raghunathan",
    "Albrecht",
    "Montgomery",
    "Szabo",
    "Quintero",
    "Fairbanks",
]
STREETS = [
    "Willow Creek",
    "Maple",
    "Harborview",
    "Old Mill",
    "Juniper",
    "Cedar Ridge",
    "Lakeshore",
    "Saint Albans",
    "Ironwood",
    "Bramble",
    "Chestnut Hill",
    "Prospect",
]
SUFFIX = ["Rd", "St", "Ave", "Blvd", "Lane", "Drive", "Court", "Way"]


class City(NamedTuple):
    """A city an address names, its state, and the first three digits of its ZIP codes."""

    name: str
    state: str
    zip_prefix: str


CITIES = [
    City("Dayton", "OH", "454"),
    City("Tucson", "AZ", "857"),
    City("Albany", "NY", "122"),
    City("Fresno", "CA", "937"),
    City("Raleigh", "NC", "276"),
    City("Boise", "ID", "837"),
    City("Spokane", "WA", "992"),
    City("Macon", "GA", "312"),
]
AREA = ["212", "312", "415", "617", "713", "503", "404", "614", "720", "919", "248", "520"]
MAILDOM = ["gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "aol.com"]
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
#: The kinds of identifier a synthetic record carries.
Kind = Literal["PERSON", "DOB", "MRN", "PHONE", "EMAIL", "ADDRESS", "SSN"]
TYPES: tuple[Kind, ...] = ("PERSON", "DOB", "MRN", "PHONE", "EMAIL", "ADDRESS", "SSN")


def identifier(kind: Kind, rng: random.Random, style: int) -> str:
    """One synthetic identifier of ``kind``, drawn from ``rng`` and written in ``style``.

    Style 0 is the canonical form; the others are the reformattings the spike measured.
    """
    form = style % 3
    match kind:
        case "PERSON":
            first, last = rng.choice(FIRST), rng.choice(LAST)
            return [f"{first} {last}", f"{last}, {first}", f"{first.upper()} {last.upper()}"][form]
        case "DOB":
            y, m, d = rng.randint(1932, 2004), rng.randint(1, 12), rng.randint(1, 28)
            return [
                f"{y:04d}-{m:02d}-{d:02d}",
                f"{m:02d}/{d:02d}/{y:04d}",
                f"{MONTHS[m - 1]} {d}, {y}",
            ][form]
        case "MRN":
            n = rng.randint(1_000_000, 99_999_999)
            return [f"{n:08d}", f"MRN-{n}", f"{n:08d}"][form]
        case "PHONE":
            a, x, line = rng.choice(AREA), str(rng.randint(201, 989)), f"{rng.randint(0, 9999):04d}"
            return [f"({a}) {x}-{line}", f"{a}-{x}-{line}", f"+1 {a} {x} {line}"][form]
        case "EMAIL":
            f, last = rng.choice(FIRST).lower(), rng.choice(LAST).lower()
            local = rng.choice([f"{f}.{last}", f"{f[0]}{last}{rng.randint(1, 99)}", f"{f}_{last}"])
            address = f"{local}@{rng.choice(MAILDOM)}"
            return address.upper() if form == 1 else address
        case "ADDRESS":
            city = rng.choice(CITIES)
            num, street, suf = rng.randint(12, 9899), rng.choice(STREETS), rng.choice(SUFFIX)
            zip_code = f"{city.zip_prefix}{rng.randint(10, 99)}"
            return [
                f"{num} {street} {suf}, {city.name}, {city.state} {zip_code}",
                f"{num} {street} {suf}",
                f"{num} {street.upper()} {suf.upper()}, {city.name.upper()} {city.state}",
            ][form]
        case "SSN":
            area, group, serial = (
                f"{rng.randint(1, 665):03d}",
                f"{rng.randint(1, 99):02d}",
                f"{rng.randint(1, 9999):04d}",
            )
            return [
                f"{area}-{group}-{serial}",
                f"{area} {group} {serial}",
                f"{area}{group}{serial}",
            ][form]
