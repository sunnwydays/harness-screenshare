"""Validate a v1 review manifest and write an offline compare.html."""
import os

from .. import feedback
from ..usage import ROOT
from .index import _list_review_ids, build_index, resolve_revision_chain, run_index  # noqa: F401
from .manifest import (  # noqa: F401  (re-exported for annotate and feedback)
    VIDEO_EXTS,
    format_observation,
    image_dimensions,
    load_manifest,
    review_dir,
    summarize,
)
from . import scaffold  # noqa: F401  (python -m harness compare init)
from .page import render_html


def render_for_server(review_id, token):
    """Render one review with loopback server endpoints and CSRF token."""
    folder = review_dir(review_id)
    data = load_manifest(folder, review_id=review_id)
    summary = summarize(data)
    annotations = feedback.load_annotations(folder, review_id)
    revision_chain = resolve_revision_chain(review_id, data)
    return render_html(
        review_id, data, summary,
        annotations=annotations,
        revision_chain=revision_chain,
        server_ctx={"token": token},
        show_index_link=False,
    )


def write_compare_html(review_id):
    """Validate and atomically write offline data/reviews/<id>/compare.html."""
    folder = review_dir(review_id)
    data = load_manifest(folder, review_id=review_id)
    summary = summarize(data)
    annotations = feedback.load_annotations(folder, review_id)
    revision_chain = resolve_revision_chain(review_id, data)
    review_ids = _list_review_ids()
    show_index_link = len(review_ids) >= 2 or (ROOT / "reviews" / "index.html").is_file()
    page = render_html(
        review_id, data, summary,
        annotations=annotations,
        revision_chain=revision_chain,
        server_ctx=None,
        show_index_link=show_index_link,
    )
    out = folder / "compare.html"
    tmp = folder / "compare.html.tmp"
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, out)
    return out, data, summary, review_ids


def run(review_id):
    out, data, summary, review_ids = write_compare_html(review_id)
    if len(review_ids) >= 2:
        build_index()
    observation = format_observation(data, summary)
    print(out.resolve().as_uri())
    print(observation)
