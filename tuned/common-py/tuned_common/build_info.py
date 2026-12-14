"""The JSON build-info stamp (docs/ARCHITECTURE.md, "Build info"): write, read, check.

Port of the three Python heredocs in tuned-common.sh: gpu_tuned_build_info_json (the
object from name[:type]=value fields), gpu_tuned_read_build_info (the .tuned_build_info
ELF section, or a legacy *_build_info text section wrapped as JSON) and
gpu_tuned__verify_json_fields (expected field values). Since 2026-12-12 also gpu_tuned_verify_build_info,
the text read-back of a named section (section_name, section_text). Since 2026-12-13 (phase 3 E1)
also the embedding itself (embed), which ran objcopy from gpu_tuned_embed_build_info_json. The logic is the heredocs'
own, so the stamp is byte-identical; what changed is that every failure is a ValueError
with a message, where the heredocs let a short file, a section that is not JSON or a
non-integer expected value end in a traceback.

A field is name[:type]=value: a dotted name nests (fork.url=... puts "url" in the "fork"
object), and :int, :bool or :null sets the JSON type (everything else is a string).
"""

from json import dumps, loads
from logging import getLogger
from pathlib import Path
from re import compile as re_compile
from re import fullmatch, search
from struct import error as StructError
from struct import unpack_from
from subprocess import DEVNULL, run
from tempfile import TemporaryDirectory
from typing import Optional, Union

logger = getLogger(__name__)

SCHEMA = "tuned-build-info/1"
SECTION = ".tuned_build_info"
_KEY_RE = re_compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_TYPES = ("str", "int", "bool", "null")

JsonValue = Union[str, int, bool, None, dict]


class BuildInfo:
    """Builds, reads and checks the one-line JSON build-info stamp."""

    @staticmethod
    def json_text(fields: list[str]) -> str:
        """The stamp for <fields>, "schema" first, as one line of ASCII JSON.

        Raises:
            ValueError: an argument without "=", a bad name or type, a non-canonical
                int, a bool that is not true/false, a control character, a duplicate,
                or a name that is both a value and a parent.
        """
        obj: dict = {"schema": SCHEMA}
        for arg in fields:
            name, sep, text = arg.partition("=")
            if not sep:
                raise ValueError(f"'{arg}' is not name=value")
            typ = "str"
            if ":" in name:
                name, typ = name.rsplit(":", 1)
            if typ not in _TYPES or not _KEY_RE.match(name):
                raise ValueError(f"bad field name or type in '{arg}'")
            value: JsonValue = text
            if typ == "int":
                if not fullmatch(r"0|[1-9][0-9]*", text):
                    raise ValueError(f"{name} is not a canonical integer: '{text}'")
                value = int(text)
            elif typ == "bool":
                if text not in ("true", "false"):
                    raise ValueError(f"{name} must be true or false, got '{text}'")
                value = text == "true"
            elif typ == "null":
                value = None
            if search(r"[\x00-\x1f]", str(value) if value is not None else ""):
                raise ValueError(f"{name} contains a control character")
            parts = name.split(".")
            node = obj
            for i, part in enumerate(parts[:-1]):
                child = node.setdefault(part, {})
                if not isinstance(child, dict):
                    parent = ".".join(parts[: i + 1])
                    raise ValueError(f"{parent} is both a value and a parent")
                node = child
            if parts[-1] in node:
                raise ValueError(f"duplicate or conflicting field {name}")
            node[parts[-1]] = value
        return dumps(obj, ensure_ascii=True, separators=(",", ":"))

    @staticmethod
    def embed(path: Path, text: str) -> bool:
        """Put <text> and a newline in <path>'s .tuned_build_info, replacing any old one.

        objcopy does the rewrite, as in bash: removing an earlier section quietly, then
        adding the new one with objcopy's own error on stderr. False when that fails.

        Raises:
            OSError: objcopy cannot be run.
        """
        with TemporaryDirectory() as work:
            stamp = Path(work, "stamp.json")
            stamp.write_text(f"{text}\n", encoding="utf-8")
            run(
                ["objcopy", "--remove-section", SECTION, str(path)],
                stdout=DEVNULL,
                stderr=DEVNULL,
                check=False,
            )
            added = run(
                ["objcopy", "--add-section", f"{SECTION}={stamp}", str(path)],
                check=False,
            )
        return added.returncode == 0

    @staticmethod
    def read(path: Path) -> str:
        """The stamp in <path>'s .tuned_build_info, or a legacy text section as JSON.

        Reads the section table itself (little-endian ELF64, every target here) and
        never rewrites the file.

        Raises:
            ValueError: not a little-endian ELF64 file, a truncated section table, a
                .tuned_build_info that is not JSON, or neither section present.
        """
        data = path.read_bytes()
        if data[:4] != b"\x7fELF" or data[4:6] != b"\x02\x01":
            raise ValueError(f"{path} is not a little-endian ELF64 file")
        try:
            sections = BuildInfo._sections(data)
        except (StructError, IndexError, ValueError):
            raise ValueError(
                f"{path} has a truncated or corrupt section table"
            ) from None
        if SECTION in sections:
            off, size = sections[SECTION]
            try:
                text = data[off : off + size].decode("utf-8").rstrip("\0\n")
                loads(text)
            except ValueError as error:
                raise ValueError(
                    f"{path}'s {SECTION} is not valid JSON ({error})"
                ) from None
            return text
        for name in sorted(sections):
            if name.endswith("_build_info"):
                off, size = sections[name]
                text = data[off : off + size].decode("utf-8", "replace").rstrip("\0\n")
                legacy = {"schema": "text", "section": name, "text": text}
                return dumps(legacy, separators=(",", ":"))
        raise ValueError(f"{path} has no {SECTION} (or legacy *_build_info) section")

    @staticmethod
    def section_name(package: str, override: str = "") -> str:
        """The section gpu_tuned_embed_build_info stamps: .<package>_build_info.

        Each byte of <package> that is not an ASCII letter or digit becomes "_", as
        bash's tr -c 'A-Za-z0-9' '_' did. A non-empty <override> is used instead,
        with a leading "." added when it has none.
        """
        if override:
            return override if override.startswith(".") else f".{override}"
        safe = "".join(
            chr(b) if chr(b).isascii() and chr(b).isalnum() else "_"
            for b in package.encode("utf-8")
        )
        return f".{safe}_build_info"

    @staticmethod
    def section_text(path: Path, name: str) -> Optional[str]:
        """The text of section <name> in <path>, as bash's $(cat) read it.

        Trailing newlines are dropped and NUL bytes removed. None when the file cannot
        be read, is not a little-endian ELF64 file, or has no such section.
        """
        try:
            data = path.read_bytes()
        except OSError:
            return None
        if data[:4] != b"\x7fELF" or data[4:6] != b"\x02\x01":
            return None
        try:
            sections = BuildInfo._sections(data)
        except (StructError, IndexError, ValueError):
            return None
        if name not in sections:
            return None
        off, size = sections[name]
        raw = data[off : off + size].replace(b"\0", b"")
        return raw.decode("utf-8", "replace").rstrip("\n")

    @staticmethod
    def mismatches(text: str, expected: list[str]) -> list[str]:
        """One message per name[:type]=value in <expected> that <text> does not hold.

        A missing field reads as None; :int and :bool compare as JSON types.

        Raises:
            ValueError: <text> is not JSON, or an expected :int is not an integer.
        """
        try:
            obj = loads(text)
        except ValueError as error:
            raise ValueError(f"the stamp is not valid JSON ({error})") from None
        problems = []
        for arg in expected:
            name, _, raw = arg.partition("=")
            typ = "str"
            if ":" in name:
                name, typ = name.rsplit(":", 1)
            want: JsonValue = raw
            if typ == "int":
                try:
                    want = int(raw)
                except ValueError:
                    raise ValueError(
                        f"expected {name}:int is not an integer: '{raw}'"
                    ) from None
            elif typ == "bool":
                want = raw == "true"
            node: Optional[JsonValue] = obj
            for part in name.split("."):
                node = node.get(part) if isinstance(node, dict) else None
            if node != want:
                problems.append(f"field {name} is {node!r}, expected {want!r}")
        return problems

    @staticmethod
    def _sections(data: bytes) -> dict[str, tuple[int, int]]:
        """Section name -> (offset, size) for every section that is not SHT_NULL."""
        (shoff,) = unpack_from("<Q", data, 0x28)
        shentsize, shnum, shstrndx = unpack_from("<HHH", data, 0x3A)
        table = []
        for i in range(shnum):
            name, typ, _, _, off, size = unpack_from(
                "<IIQQQQ", data, shoff + i * shentsize
            )
            table.append((name, typ, off, size))
        strings = table[shstrndx][2]
        return {
            BuildInfo._name(data, strings + n): (off, size)
            for n, typ, off, size in table
            if typ
        }

    @staticmethod
    def _name(data: bytes, start: int) -> str:
        """The NUL-terminated section name at <start> in the string table."""
        return data[start : data.index(b"\0", start)].decode("ascii", "replace")
