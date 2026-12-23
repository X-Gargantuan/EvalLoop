"""Read a local experiment Markdown report and render a safe online preview."""
import hashlib
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from markdown_it import MarkdownIt


def report_file(directory: Path):
    """Serve only the conventional report inside this experiment directory."""
    path = directory / "analysis" / "report.md"
    if not path.is_file():
        return None
    if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("报告文件必须位于本实验目录内")
    return path


@lru_cache(maxsize=16)
def render_markdown(source):
    # Raw HTML is escaped; MarkdownIt also rejects dangerous link protocols.
    parser = MarkdownIt("commonmark", {"html": False}).enable("table").disable("image")
    tokens = parser.parse(source)
    headings = []
    title = "实验分析报告"
    for index, token in enumerate(tokens):
        if token.type == "heading_open":
            text = tokens[index + 1].content
            anchor = "report-heading-" + str(len(headings))
            token.attrSet("id", anchor)
            headings.append(dict(id=anchor, text=text, level=int(token.tag[1:])))
            if token.tag == "h1" and title == "实验分析报告":
                title = text
    return dict(title=title, headings=headings, html=parser.renderer.render(tokens, parser.options, {}))


def load_report(directory, experiment_id):
    path = report_file(directory)
    if path is None:
        return dict(available=False, local_path=str(directory / "analysis" / "report.md"))
    data = path.read_bytes()
    source = data.decode("utf-8-sig")
    preview = render_markdown(source)
    base = "/api/experiments/" + quote(experiment_id, safe="") + "/analysis-report/markdown"
    return dict(available=True, filename="report.md", local_path=str(path),
                modified=path.stat().st_mtime, size=len(data),
                fingerprint=hashlib.sha256(data).hexdigest(), markdown=source,
                source_url=base, download_url=base + "?download=true",
                online_url="/experiments/" + quote(experiment_id, safe="") + "?tab=report",
                **preview)
