"""Training kernel: framework-neutral dataset access.

The modules here are shared by every training framework (Ultralytics today,
RF-DETR next) and by the training window:

* :mod:`.contract` — the data classes every reader, staging step and dialog
  speaks (``DatasetSnapshot``, ``DatasetEntry``, ``ClassMappingPlan``, ...);
* :mod:`.readers` — dataset sources (YOLO export on disk, classification
  folder, dataset database) turned into the contract;
* :mod:`.breakdown` — the split × class / split × tag / class × tag matrices;
* :mod:`.view` — class mapping, deterministic split and the staged training
  view (``class_map.yaml``);
* :mod:`.io` — the YAML helpers shared by the readers and the staging code;
* :mod:`.source` — one entry point that hides *which* source was opened;
* :mod:`.lineage` — machine-level training-run/image lineage ledger
  (platform.db, T33).

Nothing here imports a training framework, Qt or a translation function, so
the kernel can be tested without a window and without ``ultralytics``/``rfdetr``
installed.  Framework-specific code (hyper-parameters, worker, launcher,
export) stays in ``anylabeling/services/auto_training/<framework>/``.
"""
