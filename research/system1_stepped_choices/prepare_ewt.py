#!/usr/bin/env python3
"""Prepare the real-data external-validity dataset: UD English EWT XPOS.

Downloaded from GitHub (codeload) and converted into the same 26-class
letter-mapping format as the synthetic task:

  * the 26 most frequent XPOS tags in the training split are sorted
    alphabetically and mapped onto letters A-Z;
  * group = idx // 3, position = idx % 3  (same A-C / D-F / ... grouping);
  * each example is a context window around the target token, with a
    ``<t>`` marker inserted before it so the model knows which token to tag.
"""

from __future__ import annotations

import io
import json
import tarfile
import urllib.request
from collections import Counter
from pathlib import Path

import numpy as np

BASE = Path(__file__).parent
EWT_DIR = BASE / "datasets" / "ewt"
URL = "https://codeload.github.com/universaldependencies/UD_English-EWT/tar.gz/refs/heads/master"

N_CLASSES = 26
N_TRAIN = 30000
N_VAL = 8000
N_TEST = 16000
MAX_LEN = 32          # window: <=31 words + 1 marker
WINDOW = 15           # tokens on each side of the target
PAD, UNK, MARK = 0, 1, 2
SPECIALS = ["<pad>", "<unk>", "<t>"]


def download() -> Path:
    EWT_DIR.mkdir(parents=True, exist_ok=True)
    tarball = EWT_DIR / "UD_English-EWT.tar.gz"
    if not tarball.exists():
        print(f"downloading {URL} ...")
        urllib.request.urlretrieve(URL, tarball)
        print(f"saved {tarball} ({tarball.stat().st_size / 1e6:.1f} MB)")
    return tarball


def extract_conllu(tarball: Path) -> dict[str, str]:
    out = {}
    wanted = {
        "UD_English-EWT-master/en_ewt-ud-train.conllu": "train",
        "UD_English-EWT-master/en_ewt-ud-dev.conllu": "dev",
        "UD_English-EWT-master/en_ewt-ud-test.conllu": "test",
    }
    with tarfile.open(tarball, "r:gz") as tf:
        for member in tf.getmembers():
            key = wanted.get(member.name)
            if key and member.isfile():
                f = tf.extractfile(member)
                out[key] = f.read().decode("utf-8")
    missing = set(wanted.values()) - set(out)
    if missing:
        raise RuntimeError(f"missing conllu splits in tarball: {missing}")
    return out


def iter_sentences(text: str):
    sent = []
    for line in text.splitlines():
        if not line.strip():
            if sent:
                yield sent
                sent = []
            continue
        if line.startswith("#"):
            continue
        sent.append(line.split("\t"))
    if sent:
        yield sent


def xpos_counts(text: str) -> Counter:
    c: Counter = Counter()
    for sent in iter_sentences(text):
        for row in sent:
            if "-" in row[0] or "." in row[0]:
                continue
            if len(row) > 4 and row[4] != "_":
                c[row[4]] += 1
    return c


def build_vocab(sentences: list[list[list[str]]], cap: int = 20000,
                min_freq: int = 2) -> dict[str, int]:
    freq: Counter = Counter()
    for sent in sentences:
        for row in sent:
            if "-" in row[0] or "." in row[0]:
                continue
            freq[row[1].lower()] += 1
    vocab = {t: i for i, t in enumerate(SPECIALS)}
    for w, f in freq.most_common():
        if f < min_freq or len(vocab) >= cap + len(SPECIALS):
            break
        vocab[w] = len(vocab)
    return vocab


def make_examples(
    sentences: list[list[list[str]]],
    tags: list[str],
    vocab: dict[str, int],
    rng: np.random.Generator,
    n_max: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    tag2idx = {t: i for i, t in enumerate(tags)}
    rows: list[tuple[list[int], int]] = []
    for sent in sentences:
        words: list[str] = []
        targets: list[int] = []          # index in `words` of each target
        target_tags: list[int] = []
        for row in sent:
            if "-" in row[0] or "." in row[0]:
                continue
            words.append(row[1].lower())
            if len(row) > 4 and row[4] in tag2idx:
                targets.append(len(words) - 1)
                target_tags.append(tag2idx[row[4]])
        for ti, tidx in enumerate(targets):
            lo = max(0, tidx - WINDOW)
            hi = min(len(words), tidx + WINDOW + 1)
            window = words[lo:hi]
            offset = tidx - lo
            ids = [vocab.get(w, UNK) for w in window]
            ids = ids[:MAX_LEN - 1]
            offset = min(offset, len(ids))
            seq = ids[:offset] + [MARK] + ids[offset:]
            if len(seq) > MAX_LEN:
                seq = seq[:MAX_LEN]
            arr = np.full(MAX_LEN, PAD, dtype=np.int16)
            arr[:len(seq)] = seq
            rows.append((arr, target_tags[ti]))

    rng.shuffle(rows)
    rows = rows[:n_max]
    ids = np.stack([r[0] for r in rows])
    letter = np.array([r[1] for r in rows], dtype=np.int8)
    group = (letter // 3).astype(np.int8)
    pos = (letter % 3).astype(np.int8)
    return ids, letter, group, pos


def main() -> None:
    tarball = download()
    conllu = extract_conllu(tarball)
    print("files:", sorted(conllu.keys()))

    counts = xpos_counts(conllu["train"])
    tags = sorted(t for t, _ in counts.most_common(N_CLASSES))
    tags.sort()  # alphabetical order -> letters A..Z
    covered = sum(counts[t] for t in tags)
    total = sum(counts.values())
    print(f"top-{N_CLASSES} XPOS tags: {tags}")
    print(f"coverage: {covered}/{total} = {covered / total:.1%} of train tokens")

    sents = {k: list(iter_sentences(v)) for k, v in conllu.items()}
    vocab = build_vocab(sents["train"])
    print("vocab size:", len(vocab))

    rng = np.random.default_rng(0)
    splits = {
        "train": make_examples(sents["train"], tags, vocab, rng, N_TRAIN),
        "val": make_examples(sents["dev"], tags, vocab, rng, N_VAL),
        "test": make_examples(sents["test"], tags, vocab, rng, N_TEST),
    }

    np.savez_compressed(
        EWT_DIR / "ewt.npz",
        train_ids=splits["train"][0], train_letter=splits["train"][1],
        train_group=splits["train"][2], train_pos=splits["train"][3],
        val_ids=splits["val"][0], val_letter=splits["val"][1],
        val_group=splits["val"][2], val_pos=splits["val"][3],
        test_ids=splits["test"][0], test_letter=splits["test"][1],
        test_group=splits["test"][2], test_pos=splits["test"][3],
    )
    meta = {
        "source": URL,
        "tags": tags,
        "vocab": [w for w, _ in sorted(vocab.items(), key=lambda kv: kv[1])],
        "n_train": int(splits["train"][1].shape[0]),
        "n_val": int(splits["val"][1].shape[0]),
        "n_test": int(splits["test"][1].shape[0]),
        "tag_support_train": {t: int(counts[t]) for t in tags},
        "rule": "letter = alphabetical rank of XPOS tag; group=idx//3, pos=idx%3",
    }
    (EWT_DIR / "ewt.meta.json").write_text(json.dumps(meta, indent=2))
    for k, v in splits.items():
        print(k, v[0].shape, "letter dist head:",
              np.bincount(v[1], minlength=26)[:6])


if __name__ == "__main__":
    main()
