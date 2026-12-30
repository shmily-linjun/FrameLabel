"""Structural host Protocol contracts for core labeling controllers (T37).

Lives in the view layer (not services) and uses ``typing.Protocol`` (official stdlib
structural typing; Python >= 3.11).  This module intentionally imports **nothing** from
``anylabeling`` (not even under ``TYPE_CHECKING``), so it is a pure type-only leaf module
and cannot add edges to the import-cycle graph or SCCs.

Two-tier contract per controller:
* ``*HostProtocol`` -- **public-only** host surface (zero ``_``-prefixed members).
  ``LabelingWidget`` structurally satisfies these without inheriting them (its base
  remains ``QtWidgets.QWidget`` per T34/fork.138).
* ``*InternalHostProtocol`` -- transitional subclass adding the explicitly enumerated
  legacy private host dependencies (``_config``, etc.).  This whitelist is frozen:
  **do not add new private host members**; migrate existing ones to public host APIs
  over time and remove them from these lists.

Members are typed as ``Any`` for writable state/objects/signals or ``Callable[..., Any]``
for pure host methods called by the controller (some are both, which is typed ``Any``).
Lazy/injected host attributes
-----------------------------
Five host attributes are created on demand or injected after ``__init__`` rather
than existing on a bare ``LabelingWidget`` before first use:
``_dataset_center_window`` and ``training_lineage_dialog``/``triage_reminder_dialog``
(written by ``FileSession``), ``_should_restore_navigator`` (written by
``FileSession``/``CanvasNavigation``), and ``dataset_registry`` (injected by
``MainWindow`` at ``mainwindow.py``).  They are typed ``Any`` in the Protocols.
No ``@runtime_checkable`` is applied: these are static contracts with zero runtime cost.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

class FileSessionHostProtocol(Protocol):
    """Public host contract required by ``FileSession`` (0 private members)."""

    actions: Any
    add_recent_file: Callable[..., Any]
    adjust_scale: Callable[..., Any]
    brightness_contrast_processor: Any
    brightness_contrast_values: Any
    canvas: Any
    canvas_adjustment: Any
    close_compare_view: Callable[..., Any]
    compare_view_manager: Any
    constrain_canvas_pan: Callable[..., Any]
    current_path: Callable[..., Any]
    dataset_changed: Any
    dataset_database: Any
    dataset_image_id: Any
    dataset_read_only: Any
    dataset_registry: Any
    dataset_repository: Any
    dataset_root: Any
    dirty: Any
    error_message: Callable[..., Any]
    evaluation_panel: Any
    file_list_widget: Any
    file_search: Any
    filename: Any
    files: Any
    fn_to_index: Any
    get_label_file: Callable[..., Any]
    image: Any
    image_data: Any
    image_flags: Any
    image_path: Any
    image_tags_widget: Any
    import_external_files: Callable[..., Any]
    import_image_folder: Callable[..., Any]
    label_file: Any
    label_manager_widget: Any
    last_open_dir: Any
    load_file: Callable[..., Any]
    load_flags: Callable[..., Any]
    load_shapes: Callable[..., Any]
    may_continue: Callable[..., Any]
    navigator_dialog: Any
    no_shape: Callable[..., Any]
    open_external_file: Callable[..., Any]
    operator_gate: Any
    operator_service: Any
    other_data: Any
    output_dir: Any
    paint_canvas: Callable[..., Any]
    pan_values: Any
    recent_files: Any
    refresh_label_dialog_categories: Any
    reset_state: Callable[..., Any]
    save_file: Callable[..., Any]
    save_labels: Callable[..., Any]
    scroll_values: Any
    set_clean: Callable[..., Any]
    set_dirty: Callable[..., Any]
    set_scroll: Callable[..., Any]
    set_zoom: Callable[..., Any]
    settings: Any
    shape_text_edit: Any
    shape_text_label: Any
    status: Callable[..., Any]
    sync_review_controls: Callable[..., Any]
    toggle_actions: Callable[..., Any]
    tr: Callable[..., Any]
    training_lineage_dialog: Any
    triage_reminder_dialog: Any
    update_browse_actions: Callable[..., Any]
    update_navigator_shapes: Callable[..., Any]
    update_navigator_viewport: Callable[..., Any]
    update_thumbnail_display: Callable[..., Any]
    window: Callable[..., Any]
    zoom_mode: Any
    zoom_values: Any


class FileSessionInternalHostProtocol(FileSessionHostProtocol, Protocol):
    """Transitional host contract for ``FileSession`` including legacy private members.

    Contains 17 frozen legacy private ``_`` members used by ``FileSession``.
    Do NOT add new private members here; converge them to public host APIs instead.
    """

    _apply_dataset_access_mode: Any
    _clear_file_list: Any
    _config: Any
    _content_signature_now: Any
    _cursor_position: Any
    _dataset_center_window: Any
    _ensure_operator: Any
    _file_path_at: Any
    _invalidate_tag_library: Any
    _no_selection_slot: Any
    _operator_edit_allowed: Any
    _position_canvas_adjustment: Any
    _refresh_attribution_display: Any
    _refresh_statistics_if_visible: Any
    _refresh_tag_library_if_visible: Any
    _restore_shape_locks: Any
    _should_restore_navigator: Any


class FileListControllerHostProtocol(Protocol):
    """Public host contract required by ``FileListController`` (0 private members)."""

    apply_triage_action: Callable[..., Any]
    copy_file_path: Callable[..., Any]
    dataset_read_only: Any
    dataset_repository: Any
    dataset_root: Any
    error_message: Callable[..., Any]
    file_selection_changed: Any
    filename: Any
    image_path: Any
    image_tags_widget: Any
    import_folder_to_dataset_dialog: Callable[..., Any]
    import_images_dialog: Callable[..., Any]
    label_manager_widget: Any
    last_open_dir: Any
    load_file: Callable[..., Any]
    may_continue: Any
    move_images_to_trash: Any
    new_empty_dataset_dialog: Callable[..., Any]
    open_folder_dialog: Callable[..., Any]
    operator_service: Any
    other_data: Any
    output_dir: Any
    show_training_lineage: Callable[..., Any]
    show_trash_dialog: Callable[..., Any]
    status: Callable[..., Any]
    sync_review_controls: Any
    tr: Callable[..., Any]
    transfer_inbox_images: Callable[..., Any]
    update_browse_actions: Callable[..., Any]


class FileListControllerInternalHostProtocol(FileListControllerHostProtocol, Protocol):
    """Transitional host contract for ``FileListController`` including legacy private members.

    Contains 9 frozen legacy private ``_`` members used by ``FileListController``.
    Do NOT add new private members here; converge them to public host APIs instead.
    """

    _config: Any
    _ensure_operator: Any
    _invalidate_tag_library: Any
    _no_selection_slot: Any
    _on_batch_tags_persisted: Any
    _refresh_statistics_if_visible: Any
    _refresh_tag_library: Any
    _tag_library_entries: Any
    _ui_scale: Any


class AnnotationEditorHostProtocol(Protocol):
    """Public host contract required by ``AnnotationEditor`` (0 private members)."""

    actions: Any
    add_label: Callable[..., Any]
    attributes: Any
    canvas: Any
    dataset_image_id: Any
    dataset_read_only: Any
    dataset_repository: Any
    digit_to_label: Any
    error_message: Callable[..., Any]
    find_last_gid: Callable[..., Any]
    find_last_label: Callable[..., Any]
    flag_widget: Any
    label_dialog: Any
    label_info: Any
    label_list: Any
    label_manager_widget: Any
    operator_gate: Any
    reset_attribute: Callable[..., Any]
    set_dirty: Callable[..., Any]
    status: Callable[..., Any]
    tr: Callable[..., Any]
    unique_label_list: Any
    validate_label: Callable[..., Any]


class AnnotationEditorInternalHostProtocol(AnnotationEditorHostProtocol, Protocol):
    """Transitional host contract for ``AnnotationEditor`` including legacy private members.

    Contains 11 frozen legacy private ``_`` members used by ``AnnotationEditor``.
    Do NOT add new private members here; converge them to public host APIs instead.
    """

    _config: Any
    _get_rgb_by_label: Any
    _no_selection_slot: Any
    _on_tags_persisted: Any
    _prepare_attribution: Any
    _refresh_shape_filters: Any
    _refresh_statistics_if_visible: Any
    _relation_data_for_shapes: Any
    _runtime_shape_color_shift: Any
    _update_file_row_after_save: Any
    _update_shape_color: Any
