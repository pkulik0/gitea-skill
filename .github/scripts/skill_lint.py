"""Lint the Markdown profile used by the shipped Gitea skill."""

import re
import sys
from pathlib import Path

SKILL = Path("skills/gitea/SKILL.md")
FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
INVALID_TEXT = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
HEADING = re.compile(r"(#{1,6}) +(\S.*)")
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
LIST = re.compile(r"( *)([-+*]|\d+[.)]) +(\S.*)")
INLINE_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")
LINK = re.compile(r"!?\[([^\]]+)\]\([^)]*\)")
HTML = re.compile(r"<!--|</?[a-zA-Z][\w:-]*(?:\s+[^>]*|/?)>")
BOLD_LABEL = re.compile(r"(?:\*\*[^*]+\*\*|__[^_]+__):?")
WORDS = re.compile(r"\b[\w]+(?:[./'’-][\w]+)*\b")
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
FILLER = re.compile(
    r"\b(?:it(?: is|['’]s) (?:important|worth) to note|"
    r"this document covers|in summary|in this (?:comprehensive |detailed |step-by-step )?guide|"
    r"without further ado|delve into|in today['’]s (?:fast-paced|digital) (?:world|landscape)|"
    r"unlock the (?:power|potential) of|seamlessly (?:integrate|manage|navigate)|"
    r"take (?:your|the) .{1,40} to the next level)\b",
    re.I,
)
VAGUE_HEADINGS = {"overview", "introduction", "summary", "conclusion", "key takeaways", "important notes", "final thoughts"}
MAX_SKILL_WORDS = 1200
MAX_SECTION_WORDS = 180
MAX_PARAGRAPH_WORDS = 55
MAX_SENTENCE_WORDS = 32
MAX_LIST_ITEMS = 8
MAX_LIST_DEPTH = 2
MAX_CODE_LINES = 32


def validate_markdown(text):
    if not text.strip() or not text.endswith("\n") or INVALID_TEXT.search(text):
        raise ValueError("Skill documents must be nonempty UTF-8 Markdown with LF line endings")


def prose(text):
    # Count inline CLI arguments as a single unit, and link labels without destinations.
    return LINK.sub(r"\1", INLINE_CODE.sub("code", text))


def word_count(text):
    return sum(1 for _ in WORDS.finditer(text))


def lint(path, text):
    path = Path(path)
    errors = []

    def flag(line, message):
        errors.append((line, message))

    try:
        validate_markdown(text)
    except ValueError as error:
        return [f"{path}:1: {error}"]

    lines = text.splitlines()
    start = 0
    if path.name == "SKILL.md":
        header = FRONTMATTER.match(text)
        if not header:
            return [f"{path}:1: SKILL.md must start with YAML frontmatter"]
        start = header[0].count("\n")
        if not re.search(rf"(?m)^name: {re.escape(path.parent.name)}$", header[1]):
            flag(1, "frontmatter name must match the skill folder")
        description = re.search(r"(?m)^description: (.+)$", header[1])
        if not description or len(description[1]) > 1024:
            flag(1, "use a one-line description of at most 1,024 characters")
        if description:
            filler = FILLER.search(description[1])
            if filler:
                flag(1, f"replace filler phrase “{filler[0]}” with a concrete description")
        if "<" in header[1] or ">" in header[1]:
            flag(1, "no angle brackets in skill frontmatter")
        count = sum(len(lines[i].split()) for i in range(start, len(lines)))
        if count > MAX_SKILL_WORDS:
            flag(start + 1, f"SKILL.md body has {count} words; limit {MAX_SKILL_WORDS}. Move detail to references")

    first = next((i for i in range(start, len(lines)) if lines[i].strip()), start)
    if first >= len(lines) or not lines[first].startswith("# "):
        flag(first + 1, "start the Markdown body with one H1")

    headings = []
    heading_paths = set()
    section_line = first + 1
    section_words = 0
    paragraph_line = 0
    paragraph = []
    seen_prose = set()
    lists = []
    fence = None
    fence_line = code_lines = 0

    def check_prose(value, line, *, block=False):
        nonlocal section_words
        value = prose(value)
        count = word_count(value)
        limit = MAX_PARAGRAPH_WORDS if block else MAX_SENTENCE_WORDS
        if block:
            section_words += count
        if count > limit:
            flag(line, f"prose block has {count} words; limit {limit}. Split or shorten it")
        if block and count > MAX_SENTENCE_WORDS and any(word_count(sentence) > MAX_SENTENCE_WORDS
                                                        for sentence in SENTENCE_BREAK.split(value)):
            flag(line, f"sentence exceeds {MAX_SENTENCE_WORDS} words. Separate the instructions")
        filler = FILLER.search(value)
        if filler:
            flag(line, f"replace filler phrase “{filler[0]}” with concrete guidance")
        if HTML.search(value):
            flag(line, "use Markdown rather than raw HTML or hidden comments")
        return count

    def flush_paragraph():
        # Duplicate sentences in different recipes may document separate commands.
        if paragraph:
            value = " ".join(paragraph)
            count = check_prose(value, paragraph_line, block=True)
            if count >= 8:
                key = value.casefold()
                if key in seen_prose:
                    flag(paragraph_line, "remove the repeated prose block")
                seen_prose.add(key)
            paragraph.clear()

    def finish_section():
        if section_words > MAX_SECTION_WORDS:
            flag(section_line, f"section has {section_words} prose words; limit {MAX_SECTION_WORDS}. Split it by task")

    def before_blank(i):
        return i == start or not lines[i - 1].strip()

    def after_blank(i):
        return i + 1 == len(lines) or not lines[i + 1].strip()

    for i in range(start, len(lines)):
        line, number = lines[i], i + 1
        stripped = line.strip()
        marker = FENCE.fullmatch(line)
        if line != line.rstrip():
            flag(number, "remove trailing whitespace")
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                if not after_blank(i):
                    flag(number, "add a blank line after the code fence")
                if code_lines > MAX_CODE_LINES:
                    flag(fence_line, f"code sample has {code_lines} nonblank lines; limit {MAX_CODE_LINES}")
                if not code_lines:
                    flag(fence_line, "remove the empty code block")
                fence = None
            elif stripped:
                code_lines += 1
            continue
        if marker:
            flush_paragraph()
            if not before_blank(i):
                flag(number, "add a blank line before the code fence")
            if not re.fullmatch(r"[a-zA-Z0-9_+-]+", marker[2].strip()):
                flag(number, "label the code fence with a language")
            if not line.startswith(" "):
                lists.clear()
            fence, fence_line, code_lines = marker[1], number, 0
            continue
        if not stripped:
            flush_paragraph()
            if i > start and not lines[i - 1].strip():
                flag(number, "use one blank line between Markdown blocks")
            continue
        heading = HEADING.fullmatch(line)
        if heading:
            flush_paragraph()
            finish_section()
            lists.clear()
            seen_prose.clear()
            section_line, section_words = number, 0
            level, title = len(heading[1]), heading[2].rstrip("# ")
            if (level == 1 and i != first) or level > 3 or level > len(headings) + 1:
                flag(number, "use one H1 and do not skip levels or go deeper than H3")
            if not before_blank(i) or not after_blank(i):
                flag(number, "leave blank lines around headings")
            key = title.casefold()
            if key in VAGUE_HEADINGS:
                flag(number, "name the task or decision instead of using a generic heading")
            check_prose(title, number)
            headings[level - 1:] = [key]
            heading_path = tuple(headings)
            if heading_path in heading_paths:
                flag(number, "duplicate heading within the same section")
            heading_paths.add(heading_path)
            continue
        if stripped.startswith("|") and stripped.endswith("|"):
            flush_paragraph()
            lists.clear()
            if any(re.search(r"(?<!\\)\|", span[0]) for span in INLINE_CODE.finditer(stripped)):
                flag(number, r"escape pipes inside table cells with \|")
            for cell in re.split(r"(?<!\\)\|", prose(stripped)[1:-1]):
                check_prose(cell, number)
            continue
        if stripped in {"---", "***", "___"}:
            flush_paragraph()
            lists.clear()
            continue
        if BOLD_LABEL.fullmatch(stripped):
            flag(number, "use a real heading instead of a standalone bold label")
        item = LIST.fullmatch(line)
        if item:
            flush_paragraph()
            indent, ordered = len(item[1]), item[2][0].isdigit()
            while lists and lists[-1][0] > indent:
                lists.pop()
            if lists and lists[-1][:2] == (indent, ordered):
                lists[-1] = (indent, ordered, lists[-1][2] + 1)
            elif lists and lists[-1][0] == indent:
                lists[-1] = (indent, ordered, 1)
            else:
                lists.append((indent, ordered, 1))
            if len(lists) > MAX_LIST_DEPTH:
                flag(number, f"list nesting exceeds {MAX_LIST_DEPTH} levels. Flatten or split the list")
            if lists[-1][2] == MAX_LIST_ITEMS + 1:
                flag(number, f"list exceeds {MAX_LIST_ITEMS} sibling items. Group them by task")
            stripped = item[3]
        elif line == stripped and not paragraph:
            lists.clear()
        if not paragraph:
            paragraph_line = number
        paragraph.append(stripped)

    flush_paragraph()
    finish_section()
    if fence is not None:
        flag(fence_line, "close the code fence")
    return [f"{path}:{line}: {message}" for line, message in sorted(errors)]


def require_lint(documents):
    errors = [error for path, text in documents.items() for error in lint(path, text)]
    if errors:
        raise ValueError("\n".join(errors))


def main():
    paths = sorted(SKILL.parent.rglob("*.md"))
    try:
        if SKILL not in paths:
            raise ValueError(f"Missing required skill: {SKILL}")
        require_lint({path: path.read_bytes().decode("utf-8") for path in paths})
    except (ValueError, OSError) as error:
        sys.exit(str(error))
    print(f"Skill Markdown lint passed ({len(paths)} files).")


if __name__ == "__main__":
    main()
