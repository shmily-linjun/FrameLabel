"""Read-only dataset window policy for T12 phase 2A (fork.137).

When a second window opens a dataset that another main window is already
editing, that window is a **read-only viewer**: it uses a read-only SQLite
connection and must not reach any dataset write path.  This gate disables the
write-oriented QActions, keeps the canvas/tag/class editors read-only, and
disables the review radios.  Write methods also carry their own guards (the
gate is the UX layer, not the only enforcement).

The gate cooperates with :class:`OperatorGate`: operator gating decides what
the logged-in operator may edit; the read-only gate then removes the write
capability entirely.  Leaving read-only mode calls :meth:`restore` so the
normal enable/disable matrix can be recomputed by the operator gate.
"""

#: Actions that mutate the dataset or enter a dataset-writing workflow.  File
#: table writes (split/tags/triage/trash/move) and save paths have their own
#: guards in FileListController / FileSession / AnnotationEditor.
READ_ONLY_DISABLED_ACTIONS = (
    # Save / open external files / create / import / switch from inbox.
    "save",
    "save_auto",
    "save_with_image_data",
    "open",
    "open_video",
    "new_empty_dataset",
    "open_yolo_dataset",
    "import_project",
    "import_files",
    "open_inbox",
    "inbox_ledger",
    "dataset_center",
    "show_trash",
    # Triage state changes (the reminder stays readable).
    "triage_submit",
    "triage_approve",
    "triage_reject",
    "triage_reopen",
    # File/image deletion and object editing.
    "delete_file",
    "delete_image_file",
    "union_selection",
    "delete",
    "edit",
    "create_relation",
    "manage_relations",
    "duplicate",
    "paste",
    "undo",
    "undo_last_point",
    "remove_point",
    "create_mode",
    "create_brush_polygon_mode",
    "create_magic_wand_mode",
    "edit_mode",
    "edit_brush_mode",
    "create_rectangle_mode",
    "create_cuboid_mode",
    "create_rotation_mode",
    "create_quadrilateral_mode",
    "create_circle_mode",
    "create_line_mode",
    "create_point_mode",
    "create_line_strip_mode",
    "auto_use_last_label_mode",
    "auto_use_last_gid_mode",
    "keep_prev_mode",
    "group_selected_shapes",
    "ungroup_selected_shapes",
    "gid_manager",
    "shape_manager",
    "digit_shortcut_manager",
    # Auto labeling writes annotations; shared workspaces can write their
    # own databases (T29); keep both out of a read-only dataset window.
    "toggle_auto_labeling_widget",
    "run_all_images",
    "open_chatbot",
    "open_vqa",
    "open_pointcloud",
    "open_image_classifier",
    "open_classifier",
    "open_video_classifier",
    "open_paddleocr",
)

#: Upload actions all follow this name prefix.
READ_ONLY_DISABLED_PREFIXES = ("upload_",)

#: Actions whose enabled state is owned by DocumentStatus (set_clean/set_dirty)
#: rather than by the gate.  The read-only gate disables them, but restore
#: leaves them alone so an empty/closed view does not get a live Save/Delete.
READ_ONLY_STATE_MANAGED_ACTIONS = ("save", "delete_file")


class ReadOnlyGate:
    """Apply/restore the read-only viewer state on a labeling host."""

    def __init__(self, host):
        self.host = host

    def apply(self):
        host = self.host
        if not getattr(host, "dataset_read_only", False):
            return
        actions = getattr(host, "actions", None)
        if actions is not None:
            for name in READ_ONLY_DISABLED_ACTIONS:
                action = getattr(actions, name, None)
                if action is not None:
                    action.setEnabled(False)
            for name in dir(actions):
                if name.startswith(READ_ONLY_DISABLED_PREFIXES):
                    action = getattr(actions, name, None)
                    if action is not None:
                        action.setEnabled(False)
        canvas = getattr(host, "canvas", None)
        if canvas is not None:
            canvas.set_read_only(True)
        for attr, method in (
            ("image_tags_widget", "set_interactions_enabled"),
            ("label_manager_widget", "set_editing_enabled"),
            ("tag_library_widget", "set_editing_enabled"),
            ("tag_groups_panel", "set_editing_enabled"),
        ):
            widget = getattr(host, attr, None)
            callback = getattr(widget, method, None)
            if callable(callback):
                callback(False)
        self._disable_review_radios()

    def restore(self):
        """Re-enable actions the read-only gate disabled.

        Callers run the operator gate afterwards so operator/content rules
        determine the final state.
        """

        host = self.host
        if getattr(host, "dataset_read_only", False):
            return
        actions = getattr(host, "actions", None)
        if actions is None:
            return
        for name in READ_ONLY_DISABLED_ACTIONS:
            if name in READ_ONLY_STATE_MANAGED_ACTIONS:
                continue
            action = getattr(actions, name, None)
            if action is not None:
                action.setEnabled(True)
        for name in dir(actions):
            if name.startswith(READ_ONLY_DISABLED_PREFIXES):
                action = getattr(actions, name, None)
                if action is not None:
                    action.setEnabled(True)

    def _disable_review_radios(self):
        widget = getattr(self.host, "canvas_adjustment", None)
        radios = getattr(widget, "review_radios", None)
        if not radios:
            return
        for radio in radios.values():
            radio.setEnabled(False)


__all__ = [
    "READ_ONLY_DISABLED_ACTIONS",
    "READ_ONLY_DISABLED_PREFIXES",
    "READ_ONLY_STATE_MANAGED_ACTIONS",
    "ReadOnlyGate",
]
