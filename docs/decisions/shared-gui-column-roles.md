# A single post-import GUI role assignment

The GUI formerly assigned ID/sky roles in a dialog, automatic fit columns in
Alignment, manual fit columns in Fields & pairs and magnitude/error columns in
Photometry. These independently mutable selectors could describe different data.

From 0.10.1 Catalogs has Import and Column roles pages. The role editor is disabled
until both tables are loaded and offers only their actual columns. It assigns
optional external IDs, ICRS RA/Dec and angular units/epoch, native X/Y/unit, one
active spatial reference (Sky/XY/None), primary magnitude, uncertainty and sampling
priority. Both sky and native mappings may coexist; the active reference is chosen
once here. Plot projection is an independent display choice, never a role mutation.

ID/sky are the existing Catalog declarations. Other GUI roles are serialized under
metadata.gui_column_roles, without changing library alignment or recipe APIs.
Applying roles validates all catalogs atomically, preserves exact IDs/source rows,
clears stale results/manual pairs/WCS and resets the comparable-band confirmation.
Other analysis tabs expose read-only summaries and a navigation shortcut. The old
choose_columns function navigates to the same editor rather than opening a second
configuration. Imported control files must agree with the applied spatial roles;
they cannot silently change them. Explicit Combination expressions may still refer
to any input measurements independently of the primary photometry assignment.

Disk mode remains an independent file-source workflow. Its role selectors are
enabled only after bounded file preview; it does not materialize sources in the
main in-memory editor. It has no separate alignment column selectors.

Hover explanations cover values on readonly comboboxes, labels and save/export
buttons. Motion re-arms hints after a popdown closes; tooltip windows are transient,
topmost and bounded to the screen. Save hints distinguish numeric tables, reusable
models, fixed control pairs, recipes and visual-only plot exports.
