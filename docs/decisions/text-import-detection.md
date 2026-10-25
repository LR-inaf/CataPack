# Detect text layout and review it before import

Text detection inspects a bounded sample independently of file extension.
Comma, tab, semicolon, pipe and mixed whitespace tables are supported. Existing
explicit `format`, `names` and HUGS inputs remain available. New `delimiter`
and `header` (`auto`, True, False) overrides reproduce GUI choices in scripts
and recipes. Explicit names retain headerless semantics unless header=True.

Automatic header detection treats an all-text first record as names and a
record containing numeric fields as data. This is a heuristic: a GUI preview
shows the resulting table and permits overriding both separator and header.
Only leading blank/comment lines are skipped in delimited tables; quoted
fields, multiline CSV records, empty cells and exact IDs remain intact.

Duplicate/blank header labels receive deterministic unique names. All original
names are reserved before generating suffixes, so an existing SOURCE_ID__2 is
never overwritten. Metadata records the original label, one-based position
and resolved name for every column. Warnings and the mapping are shown in
the preview and renamed columns are reported after loading. Original files
are never rewritten. Recipe source descriptors retain parsing settings.

Fields & pairs adds an equal/auto aspect preference. equal means equal displayed
axis units, including raw degrees in RA/Dec; TAN provides a tangent-plane view.
Switching aspect changes only the axes box, preserving zoom, layer data and
fit inputs. The preference is restored across GUI sessions.

Acceptance: automatic import of the supplied whitespace and duplicate-header
catalogs, complete column retention, exact IDs and stable row numbering,
overrides for ambiguous headers, quoted CSV records, reproducible recipes,
bounded GUI preview and aspect changes that preserve data and limits.
