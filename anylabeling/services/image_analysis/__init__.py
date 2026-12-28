"""Independent image-analysis module (T28/fork.131, Qt-free).

MVP scope (confirmed by the user 2026-12-29):

* brightness analysis: gray/RGB histograms, mean/min/max brightness,
  over/under-exposure fractions, contrast, dynamic range;
* sharpness analysis: Laplacian variance and Tenengrad gradient energy;
* inputs: image directory, JSON/text image manifest, or a single image;
* outputs: versioned JSON report + per-image CSV, via Python API or CLI.

The module never imports Qt, the dataset database or annotation code, and
does not write back into datasets.  Run it independently with::

    python -m anylabeling.services.image_analysis <input> \
        --output-dir <dir>
"""

from .core import (
    CSV_COLUMNS,
    DEFAULT_EXTENSIONS,
    ImageAnalysisError,
    ImageInput,
    analyze_image,
    analyze_images,
    collect_input,
    write_csv_report,
    write_json_report,
)
from .metrics import (
    ANALYSIS_VERSION,
    CONTRACT_VERSION,
    DEFINITIONS,
    brightness_metrics,
    histograms,
    laplacian_variance,
    rgb_to_gray,
    tenengrad,
)

__all__ = [
    "ANALYSIS_VERSION",
    "CONTRACT_VERSION",
    "CSV_COLUMNS",
    "DEFAULT_EXTENSIONS",
    "DEFINITIONS",
    "ImageAnalysisError",
    "ImageInput",
    "analyze_image",
    "analyze_images",
    "brightness_metrics",
    "collect_input",
    "histograms",
    "laplacian_variance",
    "rgb_to_gray",
    "tenengrad",
    "write_csv_report",
    "write_json_report",
]
