"""Public Python API shared by scripts, notebooks and the command line."""
from .catalog import Catalog, SkyColumns
from .errors import CataPackError, CatalogError, MatchError, CandidateLimitError, CancelledError
from .resources import set_working_memory, working_memory_settings
from .io import CatalogSource, inspect_catalog, preview_catalog, open_catalog, read_catalog, read_export, write_catalog
from .matching import MatchResult, crossmatch, crossmatch_planar
from .alignment import (AlignmentError, AlignmentResult, FitResult, PlateTransform,
                        TangentPlane, align, fit_transform, project_sky, transform)
from .photometry import PhotometryError, PhotometryResult, combine_photometry, combine_matched_photometry
from .manual import ControlPairs, align_from_pairs
from .associations import AssociationSet, CombinationError
from .combination import CombinationRecipe, CombinationResult, input_column_specs
from .registration import RegistrationResult, register_catalogs
from .duplicates import DuplicateReport, find_duplicates
from .probabilistic import ProbabilisticMatch, counterparts_planar, counterparts_sky, position_covariance
from .tuning import AlignmentAdvice, DegreeStudy, DistortionMap, auto_align, distortion_map, select_degree
from .astrometry import AstrometricSolution, solve_wcs
from .disk import DiskMatchResult, crossmatch_to_disk, crossmatch_planar_to_disk
from .storage import DiskCatalog, DiskAssociations
from .project import Outcome, Project, RunSummary
from .source_registration import DiskRegistrationResult, register_sources
from .config import CatalogEntry, Config, load_config
from .config_schema import ConfigError
from .config_text import default_config_text

__version__ = "0.15.1"
__all__ = ["Project", "Outcome", "RunSummary", "Config", "CatalogEntry", "ConfigError", "load_config", "default_config_text", "set_working_memory", "working_memory_settings", "crossmatch_planar_to_disk", "crossmatch_planar", "DiskCatalog", "DiskAssociations", "DiskRegistrationResult", "register_sources", "DiskMatchResult", "crossmatch_to_disk", "AstrometricSolution", "solve_wcs", "RegistrationResult", "register_catalogs", "DuplicateReport", "find_duplicates", "ProbabilisticMatch", "counterparts_planar", "counterparts_sky", "position_covariance", "AlignmentAdvice", "DegreeStudy", "DistortionMap", "auto_align", "distortion_map", "select_degree", "Catalog", "SkyColumns", "CatalogSource", "MatchResult", "inspect_catalog", "preview_catalog",
           "open_catalog", "read_catalog", "write_catalog", "read_export", "crossmatch",
           "CataPackError", "CatalogError", "MatchError", "CandidateLimitError", "CancelledError",
           "AlignmentError", "AlignmentResult", "FitResult", "PlateTransform", "TangentPlane",
           "align", "fit_transform", "project_sky", "transform", "PhotometryError", "PhotometryResult",
           "combine_photometry", "combine_matched_photometry", "ControlPairs", "align_from_pairs",
           "AssociationSet", "CombinationError", "CombinationRecipe", "CombinationResult",
           "input_column_specs"]
