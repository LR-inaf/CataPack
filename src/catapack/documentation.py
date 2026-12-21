"""Locate the versioned offline manual without documentation dependencies."""
import json
from pathlib import Path
import webbrowser


TOPICS = {
    "index": "index.html", "quickstart": "getting-started.html",
    "catalogs": "catalogs.html", "roles": "catalogs.html#column-roles",
    "fields": "fields.html", "alignment": "alignment.html",
    "matching": "matching.html", "residuals": "residuals.html",
    "wcs": "wcs.html", "photometry": "photometry.html",
    "combination": "combination.html", "large-catalogs": "large-catalogs.html",
    "configuration": "configuration.html",
    "methods": "methods.html", "api": "api.html", "cli": "cli.html",
    "troubleshooting": "troubleshooting.html", "glossary": "glossary.html",
}


def documentation_path(topic="index"):
    """Return a packaged HTML page after checking its release manifest.

    Only predefined topic identifiers are accepted. The fragment, if any, is
    supplied separately by :func:`documentation_uri` for browser navigation.
    """
    from . import __version__
    if topic not in TOPICS:
        raise ValueError(f"Unknown documentation topic: {topic}. Use catapack docs --list.")
    bundle = Path(__file__).resolve().parent / "_docs"
    try:
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError("The offline manual is missing or damaged. Reinstall this CataPack release.") from exc
    if not isinstance(manifest,dict):
        raise RuntimeError("The offline manual manifest is damaged. Reinstall this CataPack release.")
    if manifest.get("version") != __version__:
        raise RuntimeError("The offline manual does not match this CataPack version. Reinstall or rebuild the documentation.")
    page = bundle / TOPICS[topic].split("#", 1)[0]
    if not page.is_file():
        raise RuntimeError(f"Manual page is missing: {page}. Reinstall this CataPack release.")
    return page


def documentation_uri(topic="index"):
    """Return the local file URI, including the topic's section anchor."""
    uri = documentation_path(topic).as_uri()
    if "#" in TOPICS[topic]:
        uri += "#" + TOPICS[topic].split("#", 1)[1]
    return uri


def open_documentation(topic="index"):
    """Open a manual topic; raise a useful error if no browser accepts it."""
    uri = documentation_uri(topic)
    try:
        opened = webbrowser.open(uri, new=2)
    except (webbrowser.Error, OSError) as exc:
        raise RuntimeError(f"Cannot open a browser. Open this address manually: {uri}") from exc
    if not opened:
        raise RuntimeError(f"Cannot open a browser. Open this address manually: {uri}")
    return uri


def bind_documentation(window, topic, app):
    """Bind F1 locally to an application-owned window, never globally."""
    window.bind("<F1>", lambda _: (app.show_documentation(topic), "break")[1], add="+")
