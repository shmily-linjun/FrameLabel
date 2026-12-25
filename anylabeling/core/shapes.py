"""Qt-free annotation shape data used by backend services.

The view module :mod:`anylabeling.views.labeling.shape` keeps the rendering
and Qt geometry layer; backend model adapters construct this data object
instead so they do not need a Qt binding.  The public data contract (fields,
``to_dict``/``load_from_dict``) matches the view shape.
"""

from __future__ import annotations

import copy
from uuid import uuid4

from anylabeling.core.geometry import Point, distance


class Shape:
    """Annotation shape data without rendering dependencies."""

    P_SQUARE = 0
    P_ROUND = 1
    MOVE_VERTEX = 0
    NEAR_VERTEX = 1

    KEYS = [
        "label",
        "score",
        "points",
        "group_id",
        "difficult",
        "shape_type",
        "flags",
        "description",
        "attributes",
        "kie_linking",
        "holes",
        "locked",
    ]

    line_color = None
    fill_color = None
    select_line_color = None
    select_fill_color = None
    vertex_fill_color = None
    hvertex_fill_color = None
    point_type = P_ROUND
    point_size = 4
    scale = 1.5
    line_width = 2.0
    CUBOID_FRONT_LEFT_EDGE_CENTER = 8
    CUBOID_FRONT_RIGHT_EDGE_CENTER = 9
    CUBOID_FRONT_TOP_EDGE_CENTER = 10
    CUBOID_FRONT_BOTTOM_EDGE_CENTER = 11
    CUBOID_BACK_LEFT_EDGE_CENTER = 12
    CUBOID_BACK_RIGHT_EDGE_CENTER = 13

    def __init__(
        self,
        label=None,
        score=None,
        line_color=None,
        shape_type=None,
        flags=None,
        group_id=None,
        description=None,
        difficult=False,
        direction=0,
        attributes=None,
        kie_linking=None,
    ):
        if attributes is None:
            attributes = {}
        if kie_linking is None:
            kie_linking = []
        self.label = label
        self.score = score
        self.group_id = group_id
        self.description = description
        self.difficult = difficult
        self.kie_linking = kie_linking
        self.points = []
        self.holes = []
        self.fill = False
        self.hovered = False
        self.selected = False
        self.shape_type = shape_type
        self.flags = flags
        self.other_data = {}
        self._relation_identity = uuid4().hex
        self.attributes = attributes
        self.cache_label = None
        self.cache_description = None
        self.visible = True
        self.locked = False
        self.mask = None
        self._brush_using_mask = False
        self._brush_mask_version = 0
        self.direction = direction
        self.center = None
        self.show_degrees = True
        self._highlight_index = None
        self._highlight_mode = self.NEAR_VERTEX
        self._highlight_settings = {
            self.NEAR_VERTEX: (4, self.P_ROUND),
            self.MOVE_VERTEX: (1.5, self.P_SQUARE),
        }
        self._vertex_fill_color = None
        self._closed = False
        if line_color is not None:
            self.line_color = line_color
        self.shape_type = shape_type

    def to_dict(self):
        if self.shape_type == "cuboid" and len(self.points) >= 8:
            self.sync_cuboid_depth_vector()
        dict_data = {
            "label": self.label,
            "score": self.score,
            "points": [(p.x(), p.y()) for p in self.points],
            "group_id": self.group_id,
            "description": self.description,
            "difficult": self.difficult,
            "shape_type": self.shape_type,
            "flags": self.flags,
            "attributes": self.attributes,
            "kie_linking": self.kie_linking,
        }
        if self.shape_type == "rotation":
            dict_data["direction"] = self.direction
        if self.holes and self.shape_type == "polygon":
            dict_data["holes"] = [
                [[point.x(), point.y()] for point in ring]
                for ring in self.holes
            ]
        dict_data = {**self.other_data, **dict_data}
        dict_data.pop("locked", None)
        return dict_data

    @staticmethod
    def holes_from_data(holes):
        if not holes or not isinstance(holes, (list, tuple)):
            return []
        rings = []
        for ring in holes:
            if not isinstance(ring, (list, tuple)) or len(ring) < 3:
                continue
            points = []
            for point in ring:
                if not isinstance(point, (list, tuple)) or len(point) < 2:
                    points = []
                    break
                try:
                    points.append(Point(float(point[0]), float(point[1])))
                except (TypeError, ValueError):
                    points = []
                    break
            if len(points) >= 3:
                rings.append(points)
        return rings

    def load_from_dict(self, data: dict, close=True):
        self.label = data["label"]
        self.score = data.get("score")
        self.points = [Point(p[0], p[1]) for p in data["points"]]
        self.holes = Shape.holes_from_data(data.get("holes"))
        self.group_id = data.get("group_id")
        self.description = data.get("description", "")
        self.difficult = data.get("difficult", False)
        self.shape_type = data.get("shape_type", "polygon")
        if self.shape_type != "polygon":
            self.holes = []
        self.flags = data.get("flags", {})
        self.attributes = data.get("attributes", {})
        kie_linking = data.get("kie_linking", [])
        if not isinstance(kie_linking, list) or any(
            not isinstance(linking_pair, list)
            or len(linking_pair) != 2
            or any(type(value) is not int for value in linking_pair)
            for linking_pair in kie_linking
        ):
            raise ValueError("kie_linking must be a list of integer pairs")
        self.kie_linking = kie_linking
        self.locked = False
        if self.shape_type == "rotation":
            self.direction = data.get("direction", 0)
        self.other_data = {k: v for k, v in data.items() if k not in self.KEYS}
        if self.shape_type == "cuboid" and "cuboid3d" not in self.other_data:
            self.sync_cuboid_depth_vector()
        if close:
            self.close()
        return self

    @property
    def shape_type(self):
        return self._shape_type

    @shape_type.setter
    def shape_type(self, value):
        if value is None:
            value = "polygon"
        if value not in self.get_supported_shape():
            raise ValueError(f"Unexpected shape_type: {value}")
        self._shape_type = value

    @staticmethod
    def get_supported_shape():
        return [
            "polygon",
            "rectangle",
            "rotation",
            "quadrilateral",
            "point",
            "line",
            "circle",
            "linestrip",
            "cuboid",
        ]

    def close(self):
        if self.shape_type == "rotation" and len(self.points) == 4:
            cx = (self.points[0].x() + self.points[2].x()) / 2
            cy = (self.points[0].y() + self.points[2].y()) / 2
            self.center = Point(cx, cy)
        self._closed = True

    def reach_max_points(self):
        if self.shape_type == "cuboid":
            return len(self.points) >= 8
        return len(self.points) >= 4

    def add_point(self, point):
        if self.shape_type == "rectangle":
            if not self.reach_max_points():
                self.points.append(point)
        elif self.shape_type == "cuboid":
            if len(self.points) < 8:
                self.points.append(point)
        elif self.shape_type == "quadrilateral":
            if self.points and point == self.points[0]:
                self.close()
            else:
                self.points.append(point)
                if len(self.points) == 4:
                    self.close()
        else:
            if self.points and point == self.points[0]:
                self.close()
            else:
                self.points.append(point)

    def can_add_point(self):
        if self.shape_type in ["polygon", "linestrip"]:
            return True
        if self.shape_type == "quadrilateral":
            return len(self.points) < 4
        return False

    def get_cuboid_depth_vector(self):
        cuboid_data = self.other_data.get("cuboid3d", {})
        if isinstance(cuboid_data, dict):
            depth_vector = cuboid_data.get("depth_vector", None)
            if (
                isinstance(depth_vector, (list, tuple))
                and len(depth_vector) == 2
            ):
                return [float(depth_vector[0]), float(depth_vector[1])]
        if self.shape_type == "cuboid" and len(self.points) >= 5:
            return [
                float(self.points[4].x() - self.points[0].x()),
                float(self.points[4].y() - self.points[0].y()),
            ]
        return [0.0, 0.0]

    def set_cuboid_depth_vector(
        self,
        depth_vector,
        mode="from_rectangle",
        source="manual",
    ):
        self.other_data["cuboid3d"] = {
            "version": 1,
            "mode": mode,
            "vertices2d_order": [
                "front_tl",
                "front_tr",
                "front_br",
                "front_bl",
                "back_tl",
                "back_tr",
                "back_br",
                "back_bl",
            ],
            "depth_vector": [float(depth_vector[0]), float(depth_vector[1])],
            "source": source,
        }

    def sync_cuboid_depth_vector(self):
        if self.shape_type != "cuboid" or len(self.points) < 5:
            return
        depth_vector = [
            float(self.points[4].x() - self.points[0].x()),
            float(self.points[4].y() - self.points[0].y()),
        ]
        cuboid_data = self.other_data.get("cuboid3d", {})
        mode = (
            cuboid_data.get("mode", "from_rectangle")
            if isinstance(cuboid_data, dict)
            else "from_rectangle"
        )
        source = (
            cuboid_data.get("source", "manual")
            if isinstance(cuboid_data, dict)
            else "manual"
        )
        self.set_cuboid_depth_vector(
            depth_vector=depth_vector, mode=mode, source=source
        )

    def get_cuboid_front_center(self):
        if self.shape_type != "cuboid" or len(self.points) < 4:
            return Point()
        return Point(
            (self.points[0].x() + self.points[2].x()) / 2.0,
            (self.points[0].y() + self.points[2].y()) / 2.0,
        )

    def get_cuboid_back_center(self):
        if self.shape_type != "cuboid" or len(self.points) < 8:
            return Point()
        return Point(
            (self.points[4].x() + self.points[6].x()) / 2.0,
            (self.points[4].y() + self.points[6].y()) / 2.0,
        )

    @staticmethod
    def get_mid_point(p1, p2):
        return Point(
            (p1.x() + p2.x()) / 2.0,
            (p1.y() + p2.y()) / 2.0,
        )

    def get_cuboid_visible_rear_edge_indices(self):
        if self.shape_type != "cuboid" or len(self.points) < 8:
            return []
        return [5, 6] if self.get_cuboid_depth_vector()[0] >= 0 else [4, 7]

    def get_cuboid_visible_rear_center_index(self):
        if self.shape_type != "cuboid" or len(self.points) < 8:
            return None
        if self.get_cuboid_depth_vector()[0] >= 0:
            return self.CUBOID_BACK_RIGHT_EDGE_CENTER
        return self.CUBOID_BACK_LEFT_EDGE_CENTER

    def get_cuboid_control_point(self, index):
        if self.shape_type != "cuboid" or len(self.points) < 8:
            return None
        if index < len(self.points):
            return self.points[index]
        mapping = {
            self.CUBOID_FRONT_LEFT_EDGE_CENTER: self.get_mid_point(
                self.points[0], self.points[3]
            ),
            self.CUBOID_FRONT_RIGHT_EDGE_CENTER: self.get_mid_point(
                self.points[1], self.points[2]
            ),
            self.CUBOID_FRONT_TOP_EDGE_CENTER: self.get_mid_point(
                self.points[0], self.points[1]
            ),
            self.CUBOID_FRONT_BOTTOM_EDGE_CENTER: self.get_mid_point(
                self.points[3], self.points[2]
            ),
            self.CUBOID_BACK_LEFT_EDGE_CENTER: self.get_mid_point(
                self.points[4], self.points[7]
            ),
            self.CUBOID_BACK_RIGHT_EDGE_CENTER: self.get_mid_point(
                self.points[5], self.points[6]
            ),
        }
        return mapping.get(index)

    def get_cuboid_visible_control_indices(self):
        if self.shape_type != "cuboid" or len(self.points) < 8:
            return []
        return (
            [0, 1, 2, 3]
            + self.get_cuboid_visible_rear_edge_indices()
            + [
                self.CUBOID_FRONT_LEFT_EDGE_CENTER,
                self.CUBOID_FRONT_RIGHT_EDGE_CENTER,
                self.CUBOID_FRONT_TOP_EDGE_CENTER,
                self.CUBOID_FRONT_BOTTOM_EDGE_CENTER,
                self.get_cuboid_visible_rear_center_index(),
            ]
        )

    def pop_point(self):
        return self.points.pop() if self.points else None

    def insert_point(self, i, point):
        self.points.insert(i, point)

    def remove_point(self, i):
        self.points.pop(i)

    def is_closed(self):
        return self._closed

    def set_open(self):
        self._closed = False

    def move_by(self, offset):
        self.points = [p + offset for p in self.points]
        self.holes = [
            [point + offset for point in ring] for ring in self.holes
        ]

    def move_vertex_by(self, i, offset):
        self.points[i] = self.points[i] + offset

    def highlight_vertex(self, i, action):
        self._highlight_index = i
        self._highlight_mode = action

    def highlight_clear(self):
        self._highlight_index = None

    def copy(self):
        return copy.deepcopy(self)

    def nearest_vertex(self, point, epsilon):
        min_distance = float("inf")
        min_i = None
        indices = range(len(self.points))
        if self.shape_type == "cuboid":
            indices = range(min(4, len(self.points)))
        for i in indices:
            p = self.points[i]
            dist = distance(p, point)
            if dist <= epsilon and dist < min_distance:
                min_distance = dist
                min_i = i
        return min_i

    def __len__(self):
        return len(self.points)

    def __getitem__(self, key):
        return self.points[key]

    def __setitem__(self, key, value):
        self.points[key] = value


__all__ = ["Shape"]
