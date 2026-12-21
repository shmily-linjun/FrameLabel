"""Confirmation dialog for importing an ONNX model (no YAML required)."""

from pathlib import Path

from PyQt6 import QtWidgets

from anylabeling.services.auto_labeling.onnx_import import type_choices

from .base_dialog import BaseDialog


class OnnxImportDialog(BaseDialog):
    """Show inferred model info and let the user correct type/classes."""

    def __init__(self, inspection, parent=None):
        super().__init__(parent)
        self.inspection = inspection
        self.setWindowTitle(self.tr("Import ONNX Model"))

        detected_type = inspection.suggested_type or ""
        self.info_label = QtWidgets.QLabel(
            self.tr(
                "File: %s\nDetected family: %s\nDetected task: %s\n"
                "Input: %s x %s"
            )
            % (
                Path(inspection.path).name,
                inspection.family or self.tr("Unknown"),
                inspection.task or self.tr("Unknown"),
                inspection.input_width
                if inspection.input_width is not None
                else "?",
                inspection.input_height
                if inspection.input_height is not None
                else "?",
            )
        )
        self.info_label.setWordWrap(True)
        self.add_widget(self.info_label)

        self.add_label(self.tr("Display name"))
        self.display_name_edit = QtWidgets.QLineEdit(
            Path(inspection.path).stem
        )
        self.add_widget(self.display_name_edit)

        self.add_label(self.tr("Model type"))
        self.type_combo = QtWidgets.QComboBox()
        for model_type, task in type_choices():
            self.type_combo.addItem(f"{model_type} ({task})", model_type)
        index = self.type_combo.findData(detected_type)
        if index >= 0:
            self.type_combo.setCurrentIndex(index)
        else:
            # Do not silently pick the first adapter when inference failed;
            # the user must choose one explicitly.
            self.type_combo.setCurrentIndex(-1)
        self.add_widget(self.type_combo)

        self.add_label(self.tr("Class names (one per line)"))
        self.classes_edit = QtWidgets.QPlainTextEdit()
        self.classes_edit.setMinimumHeight(140)
        names = inspection.names
        if names is None and inspection.class_count is not None:
            names = [
                f"class_{index}"
                for index in range(int(inspection.class_count))
            ]
        self.classes_edit.setPlainText("\n".join(names or []))
        self.add_widget(self.classes_edit)

        if inspection.warnings:
            warning_label = QtWidgets.QLabel("\n".join(inspection.warnings))
            warning_label.setWordWrap(True)
            self.add_widget(warning_label)

        self.add_buttons()

    def validate(self):
        if self.type_combo.currentData() is None:
            return self.tr("Choose a model type.")
        if not self.classes_edit.toPlainText().strip():
            return self.tr("Provide at least one class name.")
        return ""

    def values(self):
        model_type = self.type_combo.currentData()
        class_names = [
            line.strip()
            for line in self.classes_edit.toPlainText().splitlines()
            if line.strip()
        ]
        display_name = (
            self.display_name_edit.text().strip()
            or Path(self.inspection.path).stem
        )
        return {
            "type": model_type,
            "class_names": class_names,
            "display_name": display_name,
        }
