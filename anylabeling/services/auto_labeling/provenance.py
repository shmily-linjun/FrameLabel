"""Provenance helpers for auto-labeling results.

Model-produced shapes are written into the same annotation store as manual
shapes.  Two facts matter for later review, audit and rendering:

* ``source`` distinguishes model output (``"auto"``) from manual work;
* ``source_model`` identifies the model that produced the shapes.

The helpers only touch ``Shape.other_data`` so they work for the JSON
serializer (which spreads ``other_data``) and the dataset codec (which maps
``source``/``source_model`` to dedicated columns).
"""

AUTO_SOURCE = "auto"
EVALUATION_SOURCE = "evaluation"


def model_identity(model_config):
    """Return the stable model key for ``model_config`` (never ``None``)."""

    if not isinstance(model_config, dict):
        return ""
    name = model_config.get("name") or model_config.get("display_name") or ""
    return str(name)


def tag_shape_source(shape, source, model_name=""):
    """Attach ``source``/``source_model`` to a Shape-like object."""

    other = getattr(shape, "other_data", None)
    if other is None:
        return
    other["source"] = source
    if model_name:
        other["source_model"] = model_name


def tag_auto_shapes(shapes, model_config):
    """Mark all shapes as produced by the loaded auto-labeling model."""

    model_name = model_identity(model_config)
    for shape in shapes or []:
        tag_shape_source(shape, AUTO_SOURCE, model_name)
