"""Documentation build configuration; runtime never imports this file."""
import catapack

project = "CataPack"
author = "CataPack contributors"
release = version = catapack.__version__
extensions = ["myst_parser", "sphinx.ext.autodoc", "sphinx.ext.napoleon"]
source_suffix = {".md": "markdown", ".rst": "restructuredtext"}
html_theme = "furo"
html_title = f"CataPack {release} manual"
html_static_path = ["_static"]
html_css_files = ["manual.css"]
html_copy_source = False
html_show_sourcelink = False
html_show_search_summary = False  # No fetch() of file:// pages for snippets.
html_last_updated_fmt = None
html_theme_options = {"navigation_with_keys": True, "sidebar_hide_name": True,
                      "light_logo": "catapack-logo-light.svg", "dark_logo": "catapack-logo-dark.svg"}
html_favicon = "_static/favicon.png"
autodoc_typehints = "description"
autodoc_member_order = "bysource"
exclude_patterns = []
language = "en"
myst_heading_anchors = 3
smartquotes = False
