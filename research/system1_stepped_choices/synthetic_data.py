#!/usr/bin/env python3
"""Deterministic synthetic NLP task: predict a letter A-Z from a sentence.

Task construction
-----------------
Each example is a short sentence containing 1-2 *group cues* and 1-2
*position cues* mixed among filler words.  Cue vocabulary:

  * group cues     : two synonyms for each of the 9 groups (colors)
  * position cues  : three adverbs for each of the 3 positions

Deterministic rule (order-sensitive, requires reading the sequence):

    group     = group of the LAST group cue in the sentence
    position  = position of the FIRST position cue in the sentence
    letter_idx = 3 * group + position        (groups A-C, D-F, ..., Y-Z)

When only one cue of a type is present it is trivially the authoritative
one; when two are present the model must read their order, so a pure
bag-of-words encoder is capped well below perfect accuracy.

Groups are the 9 alphabetical ranges used by the sequential strategy:
A-C, D-F, G-I, J-L, M-O, P-R, S-U, V-X, Y-Z  (last group has only Y, Z).

Regimes
-------
* ``aligned``  - letters are assigned in order, so the alphabetical
  A-C/D-F/... grouping exactly matches the generative structure.  The group
  cue alone determines the group; the position cue alone determines the
  position within the group.
* ``scrambled`` - a fixed random permutation maps (group, position) onto
  letters, so both cues must be combined to know *any* alphabetical group /
  position.  The alphabetical hierarchy carries no generative structure.

The mapping from input to label is deterministic in both regimes.
"""

from __future__ import annotations

import json
import string
from pathlib import Path

import numpy as np

LETTERS = string.ascii_uppercase  # 26 classes, index 0..25 -> A..Z
N_GROUPS = 9                      # 8 groups of 3 + 1 group of 2 (Y, Z)
GROUP_SIZES = [3] * 8 + [2]       # size of each alphabetical group

# Two synonyms per group (9 groups -> 18 words)
GROUP_WORDS = [
    ["amber", "ochre"], ["bronze", "copper"], ["crimson", "scarlet"],
    ["violet", "mauve"], ["indigo", "cobalt"], ["olive", "khaki"],
    ["teal", "cyan"], ["jade", "emerald"], ["ivory", "pearl"],
]
# Three synonyms per position (3 positions -> 9 words)
POSITION_WORDS = [
    ["initially", "firstly", "originally"],
    ["secondly", "next", "subsequently"],
    ["finally", "lastly", "ultimately"],
]

FILLERS = [
    "the", "a", "and", "of", "in", "on", "at", "to", "for", "with",
    "from", "by", "as", "into", "over", "under", "near", "about",
    "report", "study", "signal", "pattern", "market", "river", "garden",
    "window", "letter", "system", "method", "result", "sample", "value",
    "student", "teacher", "doctor", "engine", "camera", "bridge", "forest",
    "harbor", "island", "canyon", "desert", "meadow", "valley", "summit",
    "object", "region", "season", "number", "series", "volume", "chapter",
    "detail", "factor", "series", "chance", "effort", "impact", "issue",
    "level", "order", "point", "range", "scale", "share", "speed", "stage",
    "style", "trend", "union", "unit", "basis", "case", "cost", "data",
    "field", "form", "group", "idea", "item", "kind", "line", "list",
    "mode", "name", "plan", "role", "rule", "sort", "term", "type",
    "view", "word", "works", "action", "amount", "circle", "detail",
    "energy", "force", "ground", "health", "interest", "light", "matter",
    "mind", "music", "paper", "place", "power", "reason", "sense", "space",
    "story", "table", "time", "truth", "voice", "water", "world",
]

PAD, UNK = 0, 1
SPECIALS = ["<pad>", "<unk>"]


def build_vocab() -> dict[str, int]:
    vocab: dict[str, int] = {tok: i for i, tok in enumerate(SPECIALS)}
    for word in FILLERS:
        if word not in vocab:
            vocab[word] = len(vocab)
    for pair in GROUP_WORDS:
        for w in pair:
            if w not in vocab:
                vocab[w] = len(vocab)
    for trio in POSITION_WORDS:
        for w in trio:
            if w not in vocab:
                vocab[w] = len(vocab)
    return vocab


def make_permutation(seed: int = 1234) -> np.ndarray:
    """Fixed random permutation used by the scrambled regime."""
    rng = np.random.default_rng(seed)
    perm = np.arange(26)
    rng.shuffle(perm)
    return perm


def _gen_split(
    n: int,
    rng: np.random.Generator,
    vocab: dict[str, int],
    perm: np.ndarray | None,
    seq_len: int = 24,
    min_len: int = 8,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Generate n examples. Returns (ids, letter, group, position)."""
    ids = np.full((n, seq_len), PAD, dtype=np.int16)
    letter = np.zeros(n, dtype=np.int8)
    group_t = np.zeros(n, dtype=np.int8)
    pos_t = np.zeros(n, dtype=np.int8)

    filler_ids = np.array([vocab[w] for w in FILLERS], dtype=np.int64)

    for i in range(n):
        length = int(rng.integers(min_len, seq_len + 1))
        n_g = int(rng.integers(1, 3))          # 1-2 group cues (distractor possible)
        n_p = int(rng.integers(1, 3))          # 1-2 position cues
        total = n_g + n_p
        assert length >= total, "sentence too short for cues"

        all_slots = rng.choice(length, size=total, replace=False)
        g_slots = np.sort(all_slots[:n_g])     # sentence order of group cues
        p_slots = np.sort(all_slots[n_g:])     # sentence order of position cues
        seq = list(filler_ids[rng.integers(0, len(filler_ids), size=length)])

        # group cues: independent groups; LAST one in sentence order is authoritative
        g_groups = [int(rng.integers(0, N_GROUPS)) for _ in range(n_g)]
        for slot, gg in zip(g_slots, g_groups):
            wi = int(rng.integers(0, len(GROUP_WORDS[gg])))
            seq[int(slot)] = vocab[GROUP_WORDS[gg][wi]]
        g_auth = g_groups[-1]

        # position cues: FIRST one in sentence order is authoritative.
        # Sample the authoritative position within the group size so the
        # label stays valid (Y-Z group has only two letters).
        p_auth = int(rng.integers(0, GROUP_SIZES[g_auth]))
        p_for_slots = [p_auth] + [int(rng.integers(0, 3))
                                  for _ in range(n_p - 1)]
        for slot, pp in zip(p_slots, p_for_slots):
            wi = int(rng.integers(0, len(POSITION_WORDS[pp])))
            seq[int(slot)] = vocab[POSITION_WORDS[pp][wi]]

        gen_idx = 3 * g_auth + p_auth          # generative letter index
        idx = int(perm[gen_idx]) if perm is not None else gen_idx
        letter[i] = idx
        group_t[i] = idx // 3                  # alphabetical group of the answer
        pos_t[i] = idx % 3                     # position within that group
        ids[i, :length] = seq

    return ids, letter, group_t, pos_t


def generate(
    out_dir: str | Path,
    n_train: int = 20000,
    n_val: int = 4000,
    n_test: int = 8000,
    data_seed: int = 0,
    regimes: tuple[str, ...] = ("aligned", "scrambled"),
) -> dict[str, Path]:
    """Generate and cache train/val/test .npz files for each regime."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vocab = build_vocab()
    perm_scrambled = make_permutation()
    paths: dict[str, Path] = {}

    for regime in regimes:
        rng = np.random.default_rng(data_seed)
        perm = None if regime == "aligned" else perm_scrambled
        arrays = {}
        for split, n in (("train", n_train), ("val", n_val), ("test", n_test)):
            arrays[split] = _gen_split(n, rng, vocab, perm)
        path = out_dir / f"{regime}_s{data_seed}.npz"
        np.savez_compressed(
            path,
            train_ids=arrays["train"][0], train_letter=arrays["train"][1],
            train_group=arrays["train"][2], train_pos=arrays["train"][3],
            val_ids=arrays["val"][0], val_letter=arrays["val"][1],
            val_group=arrays["val"][2], val_pos=arrays["val"][3],
            test_ids=arrays["test"][0], test_letter=arrays["test"][1],
            test_group=arrays["test"][2], test_pos=arrays["test"][3],
            perm=perm_scrambled,
        )
        meta = {
            "regime": regime,
            "data_seed": data_seed,
            "vocab": [w for w, _ in sorted(vocab.items(), key=lambda kv: kv[1])],
            "group_words": GROUP_WORDS,
            "position_words": POSITION_WORDS,
            "perm": perm_scrambled.tolist() if perm is not None else None,
            "n_train": n_train, "n_val": n_val, "n_test": n_test,
            "rule": ("group = group of LAST group cue; position = position of "
                     "FIRST position cue; letter = 3*group + position "
                     "(scrambled applies perm)"),
        }
        (out_dir / f"{regime}_s{data_seed}.meta.json").write_text(
            json.dumps(meta, indent=2))
        paths[regime] = path
    return paths


def load(path: str | Path) -> dict:
    """Load a cached dataset into a plain dict of numpy arrays."""
    z = np.load(path)
    p = Path(path)
    meta_path = p.with_name(p.name[:-4] + ".meta.json") if p.name.endswith(".npz") \
        else p.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    return {
        "ids": {"train": z["train_ids"], "val": z["val_ids"], "test": z["test_ids"]},
        "letter": {"train": z["train_letter"], "val": z["val_letter"],
                   "test": z["test_letter"]},
        "group": {"train": z["train_group"], "val": z["val_group"],
                  "test": z["test_group"]},
        "pos": {"train": z["train_pos"], "val": z["val_pos"],
                "test": z["test_pos"]},
        "meta": meta,
    }


if __name__ == "__main__":
    base = Path(__file__).parent / "datasets" / "synthetic"
    out = generate(base)
    for k, v in out.items():
        d = load(v)
        print(k, "train", d["ids"]["train"].shape,
              "letter dist", np.bincount(d["letter"]["train"], minlength=26)[:5], "...")
