"""Helpers shared by the generators that write MDX pages."""
import re

FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)")


def mdx_escape(text):
    """Escape characters MDX would read as JSX, outside code blocks and inline code."""
    out, fence = [], None
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if fence:
            # Only a fence of the opening's character, at least as long and with no info string, closes it
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line.strip()[len(m.group(1)):]:
                fence = None
            out.append(line)
            continue
        if m:
            fence = m.group(1)
            out.append(line)
            continue
        parts, last = [], 0
        for span in CODE_SPAN_RE.finditer(line):
            parts += [escape_outside_code(line[last:span.start()]), span.group(0)]
            last = span.end()
        parts.append(escape_outside_code(line[last:]))
        out.append("".join(parts))
    return "\n".join(out)


def escape_outside_code(p):
    p = re.sub(r"<(https?://[^>\s]+)>", r"[\1](\1)", p)
    p = p.replace("{", "\\{").replace("}", "\\}").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r"^(\s*)&gt;", r"\1>", p)  # keep blockquotes
