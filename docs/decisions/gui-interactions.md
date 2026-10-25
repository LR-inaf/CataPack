# Unified catalog field and direct mouse navigation

Date: 2026-10-25. Target: CataPack 0.5.

User-visible acceptance: two labelled input previews; one field with independent
reference/comparison/pair visibility; accepted pairs shown in the common display
space; left-drag box zoom, cursor-centred wheel zoom, right-drag pan without a
navigation toolbar; auto/equal residual aspect; contextual hover help; English UI.

Keep scientific fit coordinates separate from shared display coordinates.
Sky views use one tangent point/RA unwrap centre. Native column views require
compatible input planes; transformed comparison coordinates are used only when
their reference plane matches the displayed reference. Never mix raw pixels
and celestial angles on one axis. Use explicit layer and pair-source controls.

Manual selection uses an explicitly active catalog and a short click; dragging
retains box zoom. Hidden layers cannot be picked. Picking resolves only rendered
source rows. Rendering remains sampled and refreshes from complete loaded data
after navigation. Pair rendering is also bounded; analysis inputs are unchanged.
An explicit Add by ID dialog also supports exact identifiers and original
1-based source rows before unregistered mixed inputs share a display plane.
Resolve both sources and one-to-one constraints before committing a new pair.

A shared mouse controller owns and disconnects canvas callbacks and rectangle
selectors; colorbar axes are excluded. Double-click/Home restores the data view.
Residual aspect changes preserve data and statistics, and do not affect colorbars.
The default scope is the two XY panels; an explicit All panels scope also
applies aspect to counts/trends with unlike scales. Selector helper patches
must not expand scientific data limits when they are recreated.

Layout revision 0.5.1: Catalogs and Fields & pairs use a left scrollable
inspector and a resizable main pane (roughly 70% of the initial width).
Catalog previews stack vertically and use full main-pane width. Display,
fit inputs and manual pair controls move into the field inspector; the
plot keeps the full available height, apart from brief status/gesture text.
Primary Load/Align actions stay outside the scrolling viewport. Sidebar
wheel bindings are local and skip treeviews/scrollbars, preserving plot zoom
and list scrolling. Keyboard focus reveals offscreen controls. Geometry is
verified at 1050×700 and 1400×850; processing, source identity and saved data
contracts do not change.

Use English directly in GUI sources, migrating old theme names and saved
`Colonne` view modes at read boundaries. Preserve JSON scientific schemas and
recipe semantics. Tooltips have delayed display, cancel on leave/destroy/click,
and share the app's theme without global bindings.

Verification: real Tk/controller tests plus synthetic mouse events through the
canvas callbacks, exact source-row/pair assertions, sky wrap, transformed/native
views, visibility, aspect, tooltip lifecycle, preferences and saved-pair migration.
Run the existing scientific regression suite and a bounded independent review.
Desktop input is optional and must stop when the user interrupts it.

Project context: Serena was activated on the absolute workspace and its active
configuration verified. MegaMemory remains unavailable; this workspace is not a
Git root, so the existing memory binding helper cannot establish a binding.
