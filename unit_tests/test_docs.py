#!/usr/bin/python3
"""
Runs the examples in the user guide and in the documents about the internals, so that they can't get out of date.

Every code block needs a language, which decides what's checked:

- python: The blocks of a document are executed in order, as if they were a single script, with 'import silicon as si' at the top. Every
  module that's defined in them has to elaborate, unless it has inputs without a type or needs parameters.
- verilog: Code that Silicon generates. It has to be a part of the generated code of the last module that was defined above it. White
  space doesn't matter.
- text: Something that was printed by the Python code above it. That includes the message of the exception, if the code has to fail. The names
  and line numbers of files in these messages can be anything. Lines that start with 'Elaborating' can be left out.
- systemverilog, shell, diagram: Things that Silicon has nothing to do with. These are not checked.

A comment in the line above a Python block, which isn't visible in the formatted document, changes what happens:

- <!-- not run --> is for fragments that can't be executed on their own.
- <!-- error: message --> is for examples that have to fail with this message, either when they are executed or during elaboration.
"""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).parent / ".."))

import ast
import contextlib
import inspect
import io
import re
import runpy
import traceback
from typing import NamedTuple, Optional, Sequence

import pytest

import silicon as si

ROOT_DIR = Path(__file__).parent.absolute() / ".."
GUIDE_DIR = ROOT_DIR / "docs" / "guide"
INTERNALS_DIR = ROOT_DIR / "docs" / "internals"
EXAMPLES_DIR = ROOT_DIR / "examples" / "introduction"
DOCUMENTS = sorted((*GUIDE_DIR.glob("*.md"), *INTERNALS_DIR.glob("*.md")))

def get_document_id(path: Path) -> str:
    return f"{path.parent.name}/{path.name}"

class CodeBlock(NamedTuple):
    language: str
    marker: Optional[str] # The content of the comment above the block
    line: int # The line number of the first line of the code
    code: str

def get_code_blocks(text: str) -> Sequence[CodeBlock]:
    blocks = []
    lines = text.split("\n")
    start = None
    for idx, line in enumerate(lines):
        if not line.startswith("```"):
            continue
        if start is None:
            start = idx
            continue
        marker = re.fullmatch(r"<!-- (.*) -->", lines[start - 1].strip()) if start > 0 else None
        blocks.append(CodeBlock(lines[start][3:].strip(), marker[1] if marker else None, start + 2, "\n".join(lines[start + 1:idx])))
        start = None
    assert start is None, f"The code block in line {start + 1} has no end"
    return blocks

def generate_rtl(module_class: type) -> str:
    with si.Netlist().elaborate() as netlist:
        module_class()
    rtl = si.StrStream()
    netlist.generate(si.SystemVerilog(rtl))
    return str(rtl)

def needs_parameters(module_class: type) -> bool:
    if not issubclass(module_class, si.GenericModule):
        return False
    parameters = tuple(inspect.signature(module_class.construct).parameters.values())[1:]
    return any(parameter.default is parameter.empty and parameter.kind not in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD) for parameter in parameters)

def is_part_of(part: str, whole: str) -> bool:
    """
    Returns True if the lines of 'part' follow each other in 'whole'. Empty lines and the white space around lines don't matter.
    """
    part_lines, whole_lines = ([line.strip() for line in text.split("\n") if line.strip() != ""] for text in (part, whole))
    assert len(part_lines) > 0
    return any(whole_lines[idx:idx + len(part_lines)] == part_lines for idx in range(len(whole_lines)))

def hide_locations(text: str) -> str:
    """
    Replaces 'file.py:12' with something that's the same for every file and line
    """
    return re.sub(r"\S+\.(py|md):\d+", "<location>", text)

def check_document(text: str, name: str, directory: Path = GUIDE_DIR) -> int:
    """
    Checks all the code blocks of a document. Returns the number of blocks that were checked.
    """
    namespace = {"__name__": "__main__", "si": si}
    rtl = None
    output = ""
    checked_cnt = 0
    for block in get_code_blocks(text):
        location = f"{name}:{block.line}"
        if block.language == "python":
            if block.marker == "not run":
                continue
            stream = io.StringIO()
            expected_error = block.marker[len("error: "):] if block.marker is not None and block.marker.startswith("error: ") else None
            assert block.marker is None or expected_error is not None, f"{location}: unknown marker '{block.marker}'"
            error = None
            try:
                with contextlib.redirect_stdout(stream):
                    # With the empty lines, the line numbers in error messages are the ones of the document
                    exec(compile("\n" * (block.line - 1) + block.code, str(directory / name), "exec"), namespace)
                output += stream.getvalue()
                with contextlib.redirect_stdout(io.StringIO()):
                    for statement in ast.parse(block.code).body:
                        module_class = namespace[statement.name] if isinstance(statement, ast.ClassDef) else None
                        if module_class is None or not issubclass(module_class, si.Module) or needs_parameters(module_class):
                            continue
                        try:
                            rtl = generate_rtl(module_class)
                        except si.SyntaxErrorException as exception:
                            if "Top level module must have all its inputs specialized" not in " ".join(str(exception).split()):
                                raise
            except Exception as exception:
                if expected_error is None:
                    raise
                error = " ".join(str(exception).split())
                # What the user would see, without the traceback
                output += stream.getvalue() + "".join(traceback.format_exception_only(exception))
            if expected_error is not None:
                assert error is not None, f"{location}: this should be an error"
                assert expected_error in error, f"{location}: this has a different error: {error}"
        elif block.language == "verilog":
            assert rtl is not None, f"{location}: there's no module above this code"
            assert is_part_of(block.code, rtl), f"{location}: this is not what's generated:\n{rtl}"
        elif block.language == "text":
            # The progress of elaboration is only interesting if the document is about that
            printed = output if "Elaborating " in block.code else re.sub(r"^Elaborating .*\n", "", output, flags=re.MULTILINE)
            assert is_part_of(hide_locations(block.code), hide_locations(printed)), f"{location}: this is not what's printed:\n{output}"
        elif block.language in ("systemverilog", "shell", "diagram"):
            continue
        else:
            assert False, f"{location}: unknown language '{block.language}'"
        checked_cnt += 1
    return checked_cnt

@pytest.mark.parametrize("path", DOCUMENTS, ids=get_document_id)
def test_document(path: Path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path) # Some examples write files
    check_document(path.read_text(), path.name, path.parent)

def test_readme(tmp_path, monkeypatch):
    """
    The README of the repository follows the same rules as the guide
    """
    monkeypatch.chdir(tmp_path)
    text = (ROOT_DIR / "README.md").read_text()
    assert check_document(text, "README.md", ROOT_DIR) > 0
    for link in re.findall(r"\]\(([^)\s]+)\)", text):
        assert "://" in link or (ROOT_DIR / link).exists(), f"README.md has a link to {link}, which doesn't exist"

@pytest.mark.parametrize("directory", (GUIDE_DIR, INTERNALS_DIR), ids=lambda path: path.name)
def test_links(directory: Path):
    """
    Links to other files have to work, and every chapter has to be in the table of contents
    """
    linked = {}
    for path in directory.glob("*.md"):
        linked[path.name] = {link.split("#")[0] for link in re.findall(r"\]\(([^)\s]+)\)", path.read_text()) if "://" not in link}
        for link in linked[path.name] - {""}:
            assert (path.parent / link).exists(), f"{path.name} has a link to {link}, which doesn't exist"
    assert set(linked) - {"README.md"} <= linked["README.md"]

def get_anchors(text: str) -> Sequence[str]:
    """
    Returns what links can have after a '#' to get to the sections of a document. These are the rules of GitHub.
    """
    headings = re.findall(r"^#+ (.*)$", re.sub(r"^```.*?^```", "", text, flags=re.MULTILINE | re.DOTALL), re.MULTILINE)
    return [re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-") for heading in headings]

def test_link_targets():
    """
    Links to a section have to lead to one
    """
    for path in DOCUMENTS:
        for link in re.findall(r"\]\(([^)\s]+#[^)\s]+|#[^)\s]+)\)", path.read_text()):
            if "://" in link:
                continue
            name, anchor = link.split("#")
            target = path.parent / name if name != "" else path
            assert anchor in get_anchors(target.read_text()), f"{path.name} has a link to {link}, but there's no such section"

def test_names():
    """
    Everything in the text that looks like a part of Silicon has to exist
    """
    for path in DOCUMENTS:
        for name in re.findall(r"\bsi\.([A-Za-z_]\w*)", path.read_text()):
            assert hasattr(si, name), f"{path.name} mentions si.{name}, which doesn't exist"

def test_source_files():
    """
    The overview of the internals has to mention every source file, and only the ones that exist
    """
    text = (INTERNALS_DIR / "overview.md").read_text()
    mentioned = set(re.findall(r"`(\w+\.py)`", text[text.index("# What is where"):]))
    assert mentioned == {path.name for path in (ROOT_DIR / "silicon").glob("*.py")} - {"__init__.py"}

@pytest.mark.parametrize("name", sorted(path.name for path in EXAMPLES_DIR.glob("*.py")))
def test_introduction_examples(name: str, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runpy.run_path(str(EXAMPLES_DIR / name), run_name="__main__")

EXAMPLE = """
```python
class Gate(si.Module):
    a = si.Input(si.logic)
    b = si.Input(si.logic)
    y = si.Output(si.logic)
    def body(self):
        self.y <<= self.a & self.b
print("one")
print("two")
```
"""

@pytest.mark.parametrize("text, message", (
    ("```verilog\nassign y = a & b;\n```", None),
    # The last module counts, even if there was an earlier one with the same name
    ("```python\nclass Other(si.Module):\n    pass\nclass Gate(Gate):\n    pass\n```\n```verilog\nassign y = a & b;\n```", None),
    ("```verilog\nassign y = a | b;\n```", "test.md:13: this is not what's generated"),
    ("```text\none\ntwo\n```", None),
    ("```text\ntwo\none\n```", "test.md:13: this is not what's printed"),
    ("```python\nprint('Elaborating x')\nprint('three')\n```\n```text\ntwo\nthree\n```", None),
    ("```python\nprint('Elaborating x')\nprint('three')\n```\n```text\ntwo\nElaborating x\nthree\n```", None),
    ("```python\nprint('Elaborating x')\nprint('three')\n```\n```text\nElaborating y\nthree\n```", "this is not what's printed"),
    ("```\none\n```", "test.md:13: unknown language ''"),
    ("```python\nraise ValueError('wrong')\n```", "wrong"),
    ("<!-- error: wrong -->\n```python\nraise ValueError('this is wrong')\n```", None),
    ("<!-- error: wrong -->\n```python\nraise ValueError('something else')\n```", "test.md:14: this has a different error: something else"),
    ("<!-- error: wrong -->\n```python\npass\n```", "test.md:14: this should be an error"),
    ("<!-- not run -->\n```python\nGate(???)\n```", None),
    ("<!-- nut run -->\n```python\npass\n```", "test.md:14: unknown marker 'nut run'"),
    ("```python\nclass Wrong(Gate):\n    def body(self):\n        self.y <<= self.a + self.b\n```", "Can't generate adaptor"),
), ids=str)
def test_check_document(text: str, message: Optional[str]):
    """
    Makes sure that mistakes in the documents are found
    """
    if message is None:
        check_document(EXAMPLE + text, "test.md")
        return
    with pytest.raises((Exception, AssertionError)) as error:
        check_document(EXAMPLE + text, "test.md")
    assert message in " ".join(str(error.value).split())
