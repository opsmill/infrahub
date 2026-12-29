from __future__ import annotations

from itertools import product
from math import prod

MIN_PIECE_LENGTH = 3
"""The text index of Neo4j stores values in pieces of three characters, so it cannot look up a shorter text."""

MAX_PIECE_LENGTH = 32

MAX_SPELLINGS = 32
"""Each spelling is one lookup in the text index. Three letters have at most 27 spellings."""

NON_ASCII_SPELLINGS = {"i": "\u0130", "k": "\u212a"}
"""The only characters outside ASCII whose lower case holds an ASCII letter."""


def _get_character_spellings(character: str) -> str:
    lower = character.lower()
    if not lower.isalpha():
        return lower
    return lower + lower.upper() + NON_ASCII_SPELLINGS.get(lower, "")


def _get_searchable_piece(text: str) -> list[str]:
    """Return the spellings of each character of the longest piece of the text, with the fewest spellings in total."""
    longest: list[str] = []
    for start in range(len(text)):
        piece: list[str] = []
        for character in text[start : start + MAX_PIECE_LENGTH]:
            if not character.isascii():
                break
            spellings = _get_character_spellings(character=character)
            if prod(map(len, piece)) * len(spellings) > MAX_SPELLINGS:
                break
            piece.append(spellings)
        if (len(piece), -prod(map(len, piece))) > (len(longest), -prod(map(len, longest))):
            longest = piece
    return longest


def get_case_spellings(text: str) -> list[str]:
    """Return texts of which every value that contains `text`, whatever its case, contains at least one.

    A text index compares the case of the letters, so a search that ignores it looks up each spelling of a piece of
    the text. The list is empty when the text has no piece that such an index can look up.
    """
    piece = _get_searchable_piece(text=text)
    if len(piece) < MIN_PIECE_LENGTH:
        return []
    return ["".join(characters) for characters in product(*piece)]
