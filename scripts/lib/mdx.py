"""Helpers shared by the generators that write MDX pages."""
import re


def mdx_escape(text):
    """Escape characters MDX would read as JSX, outside code blocks and inline code."""
    out, fence = [], False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            out.append(line)
            continue
        if fence:
            out.append(line)
            continue
        parts = re.split(r"(`[^`]*`)", line)
        for i, p in enumerate(parts):
            if i % 2 == 0:
                p = re.sub(r"<(https?://[^>\s]+)>", r"[\1](\1)", p)
                p = p.replace("{", "\\{").replace("}", "\\}").replace("<", "&lt;").replace(">", "&gt;")
                p = re.sub(r"^(\s*)&gt;", r"\1>", p)  # keep blockquotes
            parts[i] = p
        out.append("".join(parts))
    return "\n".join(out)
