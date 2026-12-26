"""Input sets for local Eclipse scenarios. Never write into the source model."""
from codecs import BOM_UTF8
from dataclasses import dataclass
from hashlib import sha256
from itertools import islice
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

# INCLUDE paths are relative to the root deck, including those in nested files.
_INCLUDE = re.compile(
    rb"""^[ \t]*INCLUDE\b\s*(?:'([^'\r\n]+)'|"([^"\r\n]+)"|([^\s'"]+?))\s*/[ \t]*\r?$""",
    re.I | re.M,
)
_COMMENT = re.compile(rb"""'[^'\r\n]*'|"[^"\r\n]*"|--[^\r\n]*""")


class InvalidInclude(ValueError):
    """A tabular export was supplied in place of a deck include."""


@dataclass
class Inputs:
    deck: Path
    files: dict
    digest: str

    def archive(self, target):
        with ZipFile(target, "w", ZIP_DEFLATED) as archive:
            for name, path in self.files.items():
                archive.write(path, name)


def inspect_inputs(deck):
    """Hash exactly the input files, including their relative names and contents."""
    deck = Path(deck).resolve(strict=True)
    root = deck.parent
    files = {}
    digest = sha256()

    def visit(path):
        if not path.is_relative_to(root) or path.resolve() != path or ".." in path.parts:
            raise ValueError(f"External INCLUDE: {path.name}")
        if path in files.values():
            return
        name = path.relative_to(root).as_posix()
        files[name] = path
        digest.update(name.encode() + b"\0")
        with path.open("rb") as stream:
            if deck.suffix.lower() == ".hdf5":
                import hashlib
                digest.update(hashlib.file_digest(stream, "sha256").digest())
                return
            data = stream.read()
        # A results table can be renamed to .INC. GeoRead may silently skip it.
        if path != deck and b"/" not in data:
            rows = (line.strip() for line in data.splitlines() if line.strip() and not line.lstrip().startswith(b"--"))
            lines = list(islice(rows, 2))
            if (len(lines) > 1 and re.fullmatch(rb"[A-Za-z_]\w*(?:[\s,;]+[A-Za-z_]\w*)+", lines[0])
                    and re.match(rb"[+-]?\d", lines[1])):
                raise InvalidInclude(name)
        digest.update(sha256(data).digest())
        if b"INCLUDE" not in data.upper():
            return
        clean = _COMMENT.sub(lambda m: b"" if m[0].startswith(b"--") else m[0], data)
        matches = list(_INCLUDE.finditer(clean))
        if len(matches) != len(re.findall(rb"(?im)^[ \t]*INCLUDE\b", clean)):
            raise ValueError(f"Unsupported INCLUDE in {name}")
        for match in matches:
            ref = next(v for v in match.groups() if v).decode("utf-8").replace("\\", "/")
            if Path(ref).anchor or "$" in ref or any(part.startswith(".") for part in Path(ref).parts):
                raise ValueError(f"Unsupported INCLUDE: {ref}")
            visit(root / ref)

    visit(deck)
    return Inputs(deck, files, digest.hexdigest())


def edited_bytes(path, text):
    """Keep the deck's line endings and optional UTF-8 signature."""
    original = path.read_bytes()
    previous = original.decode("utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError("Expected a non-empty text file")
    text = text.replace("\r\n", "\n")
    if text == previous.replace("\r\n", "\n"):
        return None
    if b"\r\n" in original:
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8-sig" if original.startswith(BOM_UTF8) else "utf-8")


def fork(inputs, storage, target="", replacement=None):
    """Stage an isolated copy and publish only a complete, self-contained deck."""
    if target and target not in inputs.files:
        raise ValueError("Unknown scenario input")
    storage.mkdir(parents=True, exist_ok=True)
    destination = storage / uuid4().hex
    with tempfile.TemporaryDirectory(dir=storage) as folder:
        work = Path(folder)
        for name, source in inputs.files.items():
            output = work / name
            output.parent.mkdir(parents=True, exist_ok=True)
            if name == target and isinstance(replacement, bytes):
                output.write_bytes(replacement)
            else:
                shutil.copyfile(replacement if name == target else source, output)
        copied = inspect_inputs(work / inputs.deck.name)
        if not target and copied.digest != inputs.digest:
            raise ValueError("Model changed during copy")
        work.rename(destination)
    return destination / inputs.deck.name


def variants(chat):
    """Keep messages shared, but give each scenario its own agent output directories."""
    if "scenarios" not in chat:
        base = {k: chat.pop(k) for k in ("simulation", "optimization") if k in chat}
        chat["scenarios"] = {"base": base}
    cases = chat["scenarios"]
    # Old exports have no scenario tag. Keep the paused thread with its approval.
    if "threads" in chat or "thread_id" in chat:
        base = cases["base"]
        threads = base["threads"] = chat.pop("threads", [])
        thread = chat.pop("thread_id", None)
        if thread:
            owner = cases[chat.get("active_scenario", "base")] if chat.get("approval") else base
            owner["thread_id"] = thread
            if owner is not base and thread in threads:
                threads.remove(thread)
            if thread not in owner.setdefault("threads", []):
                owner["threads"].append(thread)
    return cases


def current(chat):
    return variants(chat)[chat.get("active_scenario", "base")]
