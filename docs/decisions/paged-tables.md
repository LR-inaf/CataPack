# Paged, sortable and searchable tables

Beta testers needed to check every matched star, not only the first 150 rows, and
to sort catalogs by any existing column. Inserting every row in a Tk Treeview is
too slow beyond some tens of thousands of rows, so tables keep the whole DataFrame
in memory and insert one page (200 rows) at a time.

`gui_table.TableModel` holds the logic without Tk: an optional row filter, a
stable sort, pages, and Find. It is tested directly. `gui_table.Pager` attaches it
to a Treeview created by `CataPackApp._table(parent, paged=True)`, with a bar for
Find, the filter and navigation. `CataPackApp._show` dispatches to the pager when
present, so callers stay unchanged; unpaged tables (import preview, disk workflow,
duplicate report) keep their 150-row preview.

Rules:

- Sorting is display only. It never reorders catalogs, results or exports.
- The sort covers the whole (filtered) table, not the page. Missing values go
  last in both directions. Ties keep the data order; sorts are not chained.
- Text columns whose values are all numbers sort numerically (IDs read as text).
- Find prefers an exact match of the shown text, compares numbers by value (64-bit
  IDs exactly) and falls back to a case-insensitive substring. It searches in
  display order and repeats from the selected row.
- Selection survives sorting and filtering when the row is still shown.
- Pair inspection uses `Pager.positions` (Treeview item to data row), rebuilt on
  every page through `on_render`, so a selected row always maps to its real pair.
- The Alignment table adds `reference_id` and `comparison_id` in front of the pair
  indices, so Find can locate a star.

Sorting a million rows takes well under a second, so it runs in the Tk thread.
