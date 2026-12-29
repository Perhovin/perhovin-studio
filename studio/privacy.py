"""Looks for access keys and personal data in files that are going to leave this computer."""
import os
import re
from pathlib import Path

KEYS = re.compile(rb"(?<![A-Za-z0-9])(?:hf_[A-Za-z0-9]{30,}|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_\w{60,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,})")
MARKS = (b"hf_", b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_", b"sk-", b"AKIA", b"-----BEGIN ", b"eyJ")      # every key begins with one of them, and finding them is fast
NAMED = re.compile(rb"\"(?:api_?key|access_?key|token|password|secret)\"\s*:\s*\"[^\"]{8,}\"", re.IGNORECASE)
LETTERS = re.compile(rb"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.IGNORECASE)        # an address of e-mail
HOMES = re.compile(rb"[\\/](?:users|home)[\\/]", re.IGNORECASE)
PIECE = 8 * 1024 * 1024


def owner():
    """Names that belong to the person and to this computer."""
    return {name for name in (Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")) if len(name) > 2}


def _in(piece):
    for mark in MARKS:
        at = piece.find(mark)
        while at >= 0:
            if KEYS.match(piece, at):
                return True
            at = piece.find(mark, at + 1)
    return False


def has_key(file):
    """The end of a piece is looked at once more with the next one, so a key between them is found too."""
    tail = b""
    with open(file, "rb") as opened:
        while piece := opened.read(PIECE):
            if _in(tail + piece):
                return True
            tail = piece[-200:]
    return bool(NAMED.search(_words(file)))


def _words(file):
    """The part of a file that a person could read: the whole text, or the description at the beginning of the weights."""
    with open(file, "rb") as opened:
        if Path(file).suffix == ".safetensors":
            return opened.read(min(int.from_bytes(opened.read(8), "little"), PIECE))
        text = opened.read()
    return b"" if b"\0" in text else text


def look(file, names=None):
    """What must not be sent without a thought: "key", "path", "name", "address"."""
    text, found = _words(file), []
    if has_key(file):
        found.append("key")
    if HOMES.search(text):
        found.append("path")
    if any(re.search(rb"(?<![a-z0-9])" + re.escape(name.lower().encode()) + rb"(?![a-z0-9])", text.lower()) for name in (owner() if names is None else names)):
        found.append("name")
    if LETTERS.search(text):
        found.append("address")
    return found
