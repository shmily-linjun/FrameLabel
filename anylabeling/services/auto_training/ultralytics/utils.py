"""Package-presence helpers for the training/export environment.

Only ``check_package_installed()`` remains: the export path uses it to decide
whether a format's backend must be installed first.  The label-statistics
helpers (``get_label_infos()``, ``get_task_valid_images()``,
``get_statistics_table_data()``) were removed on 2026-12-02 — they read the
labelling workspace's JSON files, which training stopped using in fork.63.
See ``CHANGELOG-fork.md`` fork.79 §11.
"""

import importlib.metadata

from packaging.specifiers import SpecifierSet


def check_package_installed(package_name, version_spec=None):
    """Check if a Python package is installed and optionally verify its version.

    Args:
        package_name: Name of the package to check
        version_spec: Optional version specification string (e.g. ">=1.0.0")

    Returns:
        bool: True if package is installed and version matches spec (if provided), False otherwise
    """
    try:
        __import__(package_name)

        if version_spec:
            try:
                installed_version = importlib.metadata.version(package_name)
                spec_set = SpecifierSet(version_spec)
                return installed_version in spec_set
            except importlib.metadata.PackageNotFoundError:
                return False

        return True
    except ImportError:
        return False
