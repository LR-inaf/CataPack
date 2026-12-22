Python API reference
====================

The signatures below come from the installed source. See the tutorials for complete workflows.

Inputs retain their original rows; arrays and tables returned in memory still require RAM. Cancellation callbacks return True to request a stop. Output paths normally must not exist.

Project
-------

.. autoclass:: catapack.Project
   :members:
   :undoc-members:

Outcome
-------

.. autoclass:: catapack.Outcome
   :members:
   :undoc-members:

RunSummary
----------

.. autoclass:: catapack.RunSummary
   :members:
   :undoc-members:

Config
------

.. autoclass:: catapack.Config
   :members:
   :undoc-members:

CatalogEntry
------------

.. autoclass:: catapack.CatalogEntry
   :members:
   :undoc-members:

ConfigError
-----------

.. autoclass:: catapack.ConfigError
   :members:
   :undoc-members:

load_config
-----------

.. autofunction:: catapack.load_config

default_config_text
-------------------

.. autofunction:: catapack.default_config_text

set_working_memory
------------------

.. autofunction:: catapack.set_working_memory

working_memory_settings
-----------------------

.. autofunction:: catapack.working_memory_settings

crossmatch_planar_to_disk
-------------------------

.. autofunction:: catapack.crossmatch_planar_to_disk

crossmatch_planar
-----------------

.. autofunction:: catapack.crossmatch_planar

DiskCatalog
-----------

.. autoclass:: catapack.DiskCatalog
   :members:
   :undoc-members:

DiskAssociations
----------------

.. autoclass:: catapack.DiskAssociations
   :members:
   :undoc-members:

DiskRegistrationResult
----------------------

.. autoclass:: catapack.DiskRegistrationResult
   :members:
   :undoc-members:

register_sources
----------------

.. autofunction:: catapack.register_sources

DiskMatchResult
---------------

.. autoclass:: catapack.DiskMatchResult
   :members:
   :undoc-members:

crossmatch_to_disk
------------------

.. autofunction:: catapack.crossmatch_to_disk

AstrometricSolution
-------------------

.. autoclass:: catapack.AstrometricSolution
   :members:
   :undoc-members:

solve_wcs
---------

.. autofunction:: catapack.solve_wcs

RegistrationResult
------------------

.. autoclass:: catapack.RegistrationResult
   :members:
   :undoc-members:

register_catalogs
-----------------

.. autofunction:: catapack.register_catalogs

DuplicateReport
---------------

.. autoclass:: catapack.DuplicateReport
   :members:
   :undoc-members:

find_duplicates
---------------

.. autofunction:: catapack.find_duplicates

ProbabilisticMatch
------------------

.. autoclass:: catapack.ProbabilisticMatch
   :members:
   :undoc-members:

counterparts_planar
-------------------

.. autofunction:: catapack.counterparts_planar

counterparts_sky
----------------

.. autofunction:: catapack.counterparts_sky

position_covariance
-------------------

.. autofunction:: catapack.position_covariance

AlignmentAdvice
---------------

.. autoclass:: catapack.AlignmentAdvice
   :members:
   :undoc-members:

DegreeStudy
-----------

.. autoclass:: catapack.DegreeStudy
   :members:
   :undoc-members:

DistortionMap
-------------

.. autoclass:: catapack.DistortionMap
   :members:
   :undoc-members:

auto_align
----------

.. autofunction:: catapack.auto_align

distortion_map
--------------

.. autofunction:: catapack.distortion_map

select_degree
-------------

.. autofunction:: catapack.select_degree

Catalog
-------

.. autoclass:: catapack.Catalog
   :members:
   :undoc-members:

SkyColumns
----------

.. autoclass:: catapack.SkyColumns
   :members:
   :undoc-members:

CatalogSource
-------------

.. autoclass:: catapack.CatalogSource
   :members:
   :undoc-members:

MatchResult
-----------

.. autoclass:: catapack.MatchResult
   :members:
   :undoc-members:

inspect_catalog
---------------

.. autofunction:: catapack.inspect_catalog

preview_catalog
---------------

.. autofunction:: catapack.preview_catalog

open_catalog
------------

.. autofunction:: catapack.open_catalog

read_catalog
------------

.. autofunction:: catapack.read_catalog

write_catalog
-------------

.. autofunction:: catapack.write_catalog

read_export
-----------

.. autofunction:: catapack.read_export

crossmatch
----------

.. autofunction:: catapack.crossmatch

CataPackError
-------------

.. autoclass:: catapack.CataPackError
   :members:
   :undoc-members:

CatalogError
------------

.. autoclass:: catapack.CatalogError
   :members:
   :undoc-members:

MatchError
----------

.. autoclass:: catapack.MatchError
   :members:
   :undoc-members:

CandidateLimitError
-------------------

.. autoclass:: catapack.CandidateLimitError
   :members:
   :undoc-members:

CancelledError
--------------

.. autoclass:: catapack.CancelledError
   :members:
   :undoc-members:

AlignmentError
--------------

.. autoclass:: catapack.AlignmentError
   :members:
   :undoc-members:

AlignmentResult
---------------

.. autoclass:: catapack.AlignmentResult
   :members:
   :undoc-members:

FitResult
---------

.. autoclass:: catapack.FitResult
   :members:
   :undoc-members:

PlateTransform
--------------

.. autoclass:: catapack.PlateTransform
   :members:
   :undoc-members:

TangentPlane
------------

.. autoclass:: catapack.TangentPlane
   :members:
   :undoc-members:

align
-----

.. autofunction:: catapack.align

fit_transform
-------------

.. autofunction:: catapack.fit_transform

project_sky
-----------

.. autofunction:: catapack.project_sky

transform
---------

.. autofunction:: catapack.transform

PhotometryError
---------------

.. autoclass:: catapack.PhotometryError
   :members:
   :undoc-members:

PhotometryResult
----------------

.. autoclass:: catapack.PhotometryResult
   :members:
   :undoc-members:

combine_photometry
------------------

.. autofunction:: catapack.combine_photometry

combine_matched_photometry
--------------------------

.. autofunction:: catapack.combine_matched_photometry

ControlPairs
------------

.. autoclass:: catapack.ControlPairs
   :members:
   :undoc-members:

align_from_pairs
----------------

.. autofunction:: catapack.align_from_pairs

AssociationSet
--------------

.. autoclass:: catapack.AssociationSet
   :members:
   :undoc-members:

CombinationError
----------------

.. autoclass:: catapack.CombinationError
   :members:
   :undoc-members:

CombinationRecipe
-----------------

.. autoclass:: catapack.CombinationRecipe
   :members:
   :undoc-members:

CombinationResult
-----------------

.. autoclass:: catapack.CombinationResult
   :members:
   :undoc-members:

input_column_specs
------------------

.. autofunction:: catapack.input_column_specs
