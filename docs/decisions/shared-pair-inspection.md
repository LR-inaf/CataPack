# Shared row-based pair inspection

Matching table selection uses the displayed row's positional reference/comparison
indices, not external IDs or source row labels. Both accepted and rejected
candidates may be inspected; rejected candidates are labelled and never added
to statistics. Alignment rows support the same action. New results/catalog roles
clear inspection state so a stale row cannot highlight different stars.

Fields & pairs draws selected stars and a connector independently of bulk drawing
caps. Residual views mark the corresponding vector, delta point, histogram values
or radial point. Matching selection initially chooses Sky match residuals;
alignment selection chooses Alignment. If a pair is absent from a subsequently
chosen alignment, the box reports that without inventing an alignment residual.
Selection may reveal off-screen points while retaining zoom span. Plot switching
and theme changes retain inspection. A clear button removes it.

Compact annotation boxes identify both IDs and the displayed residual context.
Summary text is limited; explanations move to hover hints. Display precision is
one microarcsecond or better for angular units, and one millipixel for pixels.
Rounding never changes numeric arrays, IDs, calculations or tabular exports.

Residual colorbars attach beside the actual aspect-constrained axes via a
divider, with centered anchoring. Repeated view switches must not shift/shrink
the plot. Verify plot/colorbar group centering at narrow/wide sizes, both aspects,
and repeated render/theme/source cycles. Verify selection through real Tk events,
duplicate IDs, subsets, candidates, sampling caps, missing alignment pairs,
all four residual views and reload/reset behavior.
