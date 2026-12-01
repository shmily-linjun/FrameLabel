"""Dataset-format knowledge shared by upload, database import and training.

The three consumers live in different layers (``views``, ``services/dataset``,
``services/training``) but must agree on the *facts* of a format: which file
names carry a class list, how ``names`` maps to indices, what a split directory
looks like, and where the label file of an image is.  Keeping one Qt-free
implementation here is what makes the upload path and the training statistics
report the same numbers (T13).

What does **not** belong here: interaction policy.  For example "a
``classes.txt`` wins over ``data.yaml``" is an upload decision and stays in
``views/labeling/utils/yolo_import.py``; the dataset database's "Pose layout is
rejected" decision stays in ``services/dataset/yolo_dataset.py``.
"""
