"""T32 image-level triage state machine + append-only audit tests (Qt-free)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from anylabeling.services.dataset import triage
from anylabeling.services.dataset.codec import ImageAnnotation
from anylabeling.services.dataset.connection import DatasetDatabase
from anylabeling.services.dataset.errors import DatasetFormatError
from anylabeling.services.dataset.repository import DatasetRepository
from anylabeling.services.dataset.triage import (
    STATES,
    UNRESOLVED_STATES,
    TriageError,
    TriageTransitionError,
)


def make_repository(dataset_tmp):
    database = DatasetDatabase.create(
        dataset_tmp / "xanylabeling.db", name="triage"
    )
    return database, DatasetRepository(database)


def shape(label="cat", shape_id="s1", **overrides):
    item = {
        "label": label,
        "shape_type": "rectangle",
        "points": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]],
        "shape_id": shape_id,
    }
    item.update(overrides)
    return item


def annotation(**overrides):
    values = {
        "shapes": [shape()],
        "flags": {},
        "tags": [],
        "description": "",
        "relations": [],
    }
    values.update(overrides)
    return ImageAnnotation(**values)


def make_in_state(repository, state, rel_path="images/a.png"):
    image_id = repository.add_image(rel_path)
    if state == "unlabeled":
        return image_id
    repository.save_annotation(
        image_id,
        annotation(shapes=[shape(shape_id=f"shape-{image_id}")]),
    )
    if state == "labeling":
        return image_id
    triage.transition_images(repository, [image_id], "submit")
    if state == "review":
        return image_id
    triage.transition_images(
        repository,
        [image_id],
        "approve" if state == "finalized" else "reject",
    )
    return image_id


# --- constants / pure helpers ---------------------------------------------
def test_state_constants_and_action_table():
    assert STATES == ("unlabeled", "labeling", "review", "finalized", "rejected")
    assert UNRESOLVED_STATES == ("unlabeled", "labeling", "review")
    assert triage.allowed_actions("unlabeled") == ()
    assert triage.allowed_actions("labeling") == ("submit",)
    assert triage.allowed_actions("review") == ("approve", "reject", "reopen")
    assert triage.allowed_actions("finalized") == ("reopen",)
    assert triage.allowed_actions("rejected") == ("submit", "reopen")
    with pytest.raises(TriageError):
        triage.allowed_actions("checked")

    expected = {
        ("labeling", "submit"): "review",
        ("rejected", "submit"): "review",
        ("review", "approve"): "finalized",
        ("review", "reject"): "rejected",
        ("review", "reopen"): "labeling",
        ("finalized", "reopen"): "labeling",
        ("rejected", "reopen"): "labeling",
    }
    for state in STATES:
        for action in ("submit", "approve", "reject", "reopen"):
            assert triage.target_state_for_action(
                state, action
            ) == expected.get((state, action))
    assert triage.target_state_for_action("labeling", "bogus") is None
    assert triage.target_state_for_action("bogus", "submit") is None


def test_has_annotation_content():
    assert triage.has_annotation_content() is False
    assert triage.has_annotation_content(shapes=[], flags={}, tags=[], description="", relations=[]) is False
    assert triage.has_annotation_content(shapes=[shape()]) is True
    assert triage.has_annotation_content(flags={"blurry": True}) is True
    assert triage.has_annotation_content(flags={"blurry": False}) is True
    assert triage.has_annotation_content(flags={}) is False
    assert triage.has_annotation_content(tags=["a"]) is True
    assert triage.has_annotation_content(description="note") is True
    assert triage.has_annotation_content(description="") is False
    assert triage.has_annotation_content(
        relations=[{"subject_id": "s1", "object_id": "s2", "label": "near"}]
    ) is True


def test_content_signature_is_stable_and_canonical():
    base = dict(
        shapes=[shape()],
        flags={"blurry": False},
        tags=["a", "b"],
        description="note",
        relations=[],
    )
    first = triage.content_signature(**base)
    # Same content, different dictionary key order / tuple points.
    reordered = dict(
        shapes=[
            {
                "shape_id": "s1",
                "points": [(0, 0), (2, 0), (2, 2), (0, 2)],
                "shape_type": "rectangle",
                "label": "cat",
            }
        ],
        flags={"blurry": False},
        tags=("a", "b"),
        description="note",
        relations=(),
    )
    assert triage.content_signature(**reordered) == first
    # The loaded form (defaults filled in) must hash the same as the short form.
    full = dict(
        shapes=[
            {
                "label": "cat",
                "score": None,
                "points": [[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]],
                "group_id": None,
                "difficult": False,
                "shape_type": "rectangle",
                "flags": {},
                "attributes": {},
                "kie_linking": [],
                "description": "",
                "review_status": "pending",
                "shape_id": "s1",
            }
        ],
        flags={"blurry": False},
        tags=["a", "b"],
        description="note",
        relations=[],
    )
    assert triage.content_signature(**full) == first

    for change in (
        dict(shapes=[shape(points=[[0, 0], [3, 0], [3, 3], [0, 3]])]),
        dict(flags={"blurry": True}),
        dict(tags=["a"]),
        dict(description="other"),
    ):
        assert triage.content_signature(**{**base, **change}) != first

    # Legacy diagonal rectangles normalize to the four-point contract.
    diagonal = dict(
        shapes=[
            shape(points=[[2.0, 2.0], [0.0, 0.0]])
        ]
    )
    four_point = dict(
        shapes=[
            shape(points=[[0.0, 0.0], [2.0, 0.0], [2.0, 2.0], [0.0, 2.0]])
        ]
    )
    assert triage.content_signature(**diagonal) == triage.content_signature(
        **four_point
    )

    # Relations count only when their endpoints are stored shapes.
    two_shapes = [shape("cat", "s1"), shape("dog", "s2", points=[[3, 3], [5, 3], [5, 5], [3, 5]])]
    dangling = [{"subject_id": "s1", "object_id": "missing", "label": "near"}]
    valid = [{"subject_id": "s1", "object_id": "s2", "label": "near", "score": 0.5}]
    no_rel = triage.content_signature(shapes=two_shapes, relations=[])
    assert triage.content_signature(shapes=two_shapes, relations=dangling) == no_rel
    with_rel = triage.content_signature(shapes=two_shapes, relations=valid)
    assert with_rel != no_rel
    assert triage.content_signature(
        shapes=two_shapes,
        relations=[{**valid[0], "score": 0.9}],
    ) != with_rel


# --- automatic state on content save --------------------------------------
def test_save_annotation_moves_unlabeled_to_labeling(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        assert triage.get_state(repository, image_id) == "unlabeled"
        assert triage.audit_history(repository, image_id) == []

        # Saving an empty annotation leaves an unlabeled image unlabeled.
        repository.save_annotation(image_id, annotation(shapes=[]))
        assert triage.get_state(repository, image_id) == "unlabeled"
        assert triage.audit_history(repository, image_id) == []

        repository.save_annotation(image_id, annotation())
        assert triage.get_state(repository, image_id) == "labeling"
        history = triage.audit_history(repository, image_id)
        assert len(history) == 1
        entry = history[0]
        assert entry["image_id"] == image_id
        assert entry["rel_path"] == "images/a.png"
        assert entry["from_state"] == "unlabeled"
        assert entry["to_state"] == "labeling"
        assert entry["editor"] == "none"
        assert entry["reason"] == "content_saved"
        assert entry["source"] == "save_annotation"
        assert entry["created_at"].endswith("Z")
        assert datetime.fromisoformat(
            entry["created_at"].replace("Z", "+00:00")
        ).tzinfo is not None

        # Saving the same content again (short or loaded form) is a no-op.
        repository.save_annotation(image_id, annotation())
        loaded = repository.load_annotation(image_id)
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "labeling"
        assert len(triage.audit_history(repository, image_id)) == 1

        # Editing content while already labeling does not append another row.
        loaded.description = "first edit"
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "labeling"
        assert len(triage.audit_history(repository, image_id)) == 1

        # Clearing the content goes back to unlabeled, with the editor recorded.
        repository.save_annotation(
            image_id, annotation(shapes=[]), editor="bob"
        )
        assert triage.get_state(repository, image_id) == "unlabeled"
        history = triage.audit_history(repository, image_id)
        assert [row["to_state"] for row in history] == ["labeling", "unlabeled"]
        assert history[-1]["from_state"] == "labeling"
        assert history[-1]["editor"] == "bob"
        assert history[-1]["reason"] == "content_saved"
        assert history[-1]["source"] == "save_annotation"
    finally:
        database.close()


def test_extra_split_author_and_modified_at_never_reset_state(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        repository.save_annotation(image_id, annotation())
        triage.transition_images(repository, [image_id], "submit")
        assert triage.get_state(repository, image_id) == "review"
        history_before = triage.audit_history(repository, image_id)
        assert len(history_before) == 2

        # VQA/Chatbot style: only image-level extra changes.
        loaded = repository.load_annotation(image_id)
        loaded.extra = {"vqaData": {"question": "q", "answer": "a"}}
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "review"
        assert len(triage.audit_history(repository, image_id)) == 2
        assert repository.load_annotation(image_id).extra == {
            "vqaData": {"question": "q", "answer": "a"}
        }

        # split-only change.
        loaded = repository.load_annotation(image_id)
        loaded.split = "val"
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "review"
        assert len(triage.audit_history(repository, image_id)) == 2
        assert repository.get_image(image_id)["split"] == "val"

        # author/modified_at only.
        repository.save_annotation(
            image_id,
            loaded,
            editor="alice",
            modified_at="2026-12-01T12:00:00+08:00",
        )
        assert triage.get_state(repository, image_id) == "review"
        assert len(triage.audit_history(repository, image_id)) == 2

        # split + editor + extra together still do not reset the state.
        loaded = repository.load_annotation(image_id)
        loaded.split = "test"
        loaded.extra = {"other": 1}
        loaded.editor = "carol"
        loaded.modified_at = "2026-12-02T00:00:00Z"
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "review"
        assert len(triage.audit_history(repository, image_id)) == 2

        # A real content change does reset.
        loaded = repository.load_annotation(image_id)
        loaded.description = "real change"
        repository.save_annotation(image_id, loaded, editor="alice")
        assert triage.get_state(repository, image_id) == "labeling"
        history = triage.audit_history(repository, image_id)
        assert len(history) == 3
        assert history[-1]["from_state"] == "review"
        assert history[-1]["to_state"] == "labeling"
        assert history[-1]["editor"] == "alice"
        assert history[-1]["reason"] == "content_saved"
        assert history[-1]["source"] == "save_annotation"
    finally:
        database.close()


def test_sync_state_false_preserves_state_on_content_change(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, "review", "images/a.png")
        loaded = repository.load_annotation(image_id)
        loaded.description = "changed while preserving state"
        repository.save_annotation(image_id, loaded, sync_state=False)
        assert triage.get_state(repository, image_id) == "review"
        assert len(triage.audit_history(repository, image_id)) == 2
        assert (
            repository.load_annotation(image_id).description
            == "changed while preserving state"
        )
        # A later real change with sync_state=True sees the stored content.
        loaded = repository.load_annotation(image_id)
        loaded.description = "another change"
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "labeling"
        assert len(triage.audit_history(repository, image_id)) == 3
    finally:
        database.close()


@pytest.mark.parametrize("state", ["review", "finalized", "rejected"])
def test_content_edit_in_review_finalized_rejected_reopens_labeling(
    dataset_tmp, state
):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, state)
        before = len(triage.audit_history(repository, image_id))
        loaded = repository.load_annotation(image_id)
        loaded.description = "edited after review"
        repository.save_annotation(image_id, loaded, editor="dana")
        assert triage.get_state(repository, image_id) == "labeling"
        history = triage.audit_history(repository, image_id)
        assert len(history) == before + 1
        assert history[-1]["from_state"] == state
        assert history[-1]["to_state"] == "labeling"
        assert history[-1]["editor"] == "dana"
        assert history[-1]["reason"] == "content_saved"
        assert history[-1]["source"] == "save_annotation"
    finally:
        database.close()


@pytest.mark.parametrize(
    "mutation",
    [
        {"tags": ["tag-a"]},
        {"flags": {"blurry": True}},
        {"description": "image note"},
    ],
)
def test_tags_flags_and_description_are_content(dataset_tmp, mutation):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        repository.save_annotation(image_id, annotation(shapes=[], **mutation))
        assert triage.get_state(repository, image_id) == "labeling"
        history = triage.audit_history(repository, image_id)
        assert len(history) == 1
        assert history[0]["from_state"] == "unlabeled"
        assert history[0]["to_state"] == "labeling"
    finally:
        database.close()


def test_relations_are_content_and_move_review_to_labeling(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        shapes = [
            shape("cat", "s1"),
            shape(
                "dog",
                "s2",
                points=[[3.0, 3.0], [5.0, 3.0], [5.0, 5.0], [3.0, 5.0]],
            ),
        ]
        repository.save_annotation(image_id, annotation(shapes=shapes))
        triage.transition_images(repository, [image_id], "submit")
        assert triage.get_state(repository, image_id) == "review"

        loaded = repository.load_annotation(image_id)
        loaded.relations = [
            {"subject_id": "s1", "object_id": "s2", "label": "near", "score": 0.5}
        ]
        repository.save_annotation(image_id, loaded)
        assert triage.get_state(repository, image_id) == "labeling"
        history = triage.audit_history(repository, image_id)
        assert history[-1]["from_state"] == "review"
        assert history[-1]["to_state"] == "labeling"
        assert repository.load_annotation(image_id).relations == [
            {"subject_id": "s1", "object_id": "s2", "label": "near", "score": 0.5}
        ]
    finally:
        database.close()


# --- explicit actions ------------------------------------------------------
@pytest.mark.parametrize("state", STATES)
@pytest.mark.parametrize("action", ["submit", "approve", "reject", "reopen"])
def test_transition_action_matrix(dataset_tmp, state, action):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, state)
        before_state = triage.get_state(repository, image_id)
        assert before_state == state
        before_audit = triage.audit_history(repository, image_id)
        target = triage.target_state_for_action(state, action)
        if target is None:
            with pytest.raises(TriageTransitionError):
                triage.transition_images(repository, [image_id], action)
            assert triage.get_state(repository, image_id) == state
            assert triage.audit_history(repository, image_id) == before_audit
            return

        result = triage.transition_images(
            repository,
            [image_id],
            action,
            editor="alice",
            now="2026-12-27T01:02:03Z",
        )
        assert result == [
            {
                "image_id": image_id,
                "from_state": state,
                "to_state": target,
                "changed": True,
            }
        ]
        assert triage.get_state(repository, image_id) == target
        history = triage.audit_history(repository, image_id)
        assert len(history) == len(before_audit) + 1
        entry = history[-1]
        assert entry["from_state"] == state
        assert entry["to_state"] == target
        assert entry["rel_path"] == "images/a.png"
        assert entry["editor"] == "alice"
        assert entry["reason"] == action
        assert entry["source"] == "ui"
        assert entry["created_at"] == "2026-12-27T01:02:03.000Z"
    finally:
        database.close()


def test_set_images_state_is_a_direct_choice_from_any_state(dataset_tmp):
    """fork.128: the UI review radios/menu set the target state directly."""

    _database, repository = make_repository(dataset_tmp)
    states = ("unlabeled", "labeling", "review", "finalized", "rejected")
    ids = {
        state: make_in_state(repository, state, f"images/{state}.png")
        for state in states
    }
    before = {
        state: triage.audit_history(repository, image_id)
        for state, image_id in ids.items()
    }

    # Every current state (including unlabeled) can be approved directly.
    changes = triage.set_images_state(
        repository,
        list(ids.values()),
        "finalized",
        action="approve",
        editor="tester",
        now="2026-12-28T09:00:00Z",
    )
    # The image already in finalized is skipped (no audit row for it).
    assert len(changes) == len(states) - 1
    assert {change["from_state"] for change in changes} == set(
        states
    ) - {"finalized"}
    assert {change["to_state"] for change in changes} == {"finalized"}
    for state, image_id in ids.items():
        assert repository.find_image(f"images/{state}.png")["state"] == (
            "finalized"
        )
        history = triage.audit_history(repository, image_id)
        if state == "finalized":
            assert history == before[state]
            continue
        assert len(history) == len(before[state]) + 1
        assert history[-1]["from_state"] == state
        assert history[-1]["to_state"] == "finalized"
        assert history[-1]["editor"] == "tester"
        assert history[-1]["reason"] == "approve"
        assert history[-1]["source"] == "ui"
        assert history[-1]["created_at"] == "2026-12-28T09:00:00.000Z"

    # Choosing the same state is a no-op: no audit row, no changed entry.
    audits_before = {
        state: triage.audit_history(repository, image_id)
        for state, image_id in ids.items()
    }
    assert (
        triage.set_images_state(
            repository, list(ids.values()), "finalized", action="approve"
        )
        == []
    )
    for state, image_id in ids.items():
        assert triage.audit_history(repository, image_id) == audits_before[
            state
        ]

    # Directly move one image back to rejected, then to review/labeling.
    first_id = ids["unlabeled"]
    triage.set_images_state(
        repository, [first_id], "rejected", action="reject", editor="rev"
    )
    assert repository.get_image(first_id)["state"] == "rejected"
    triage.set_images_state(
        repository, [first_id], "review", action="submit", editor="rev"
    )
    assert repository.get_image(first_id)["state"] == "review"
    triage.set_images_state(
        repository, [first_id], "labeling", action="reopen", editor="rev"
    )
    assert repository.get_image(first_id)["state"] == "labeling"
    reasons = [
        entry["reason"]
        for entry in triage.audit_history(repository, first_id)
    ]
    assert reasons[-3:] == ["reject", "submit", "reopen"]

    # A missing image fails atomically and leaves every state unchanged.
    audits_before = {
        state: triage.audit_history(repository, image_id)
        for state, image_id in ids.items()
    }
    with pytest.raises(TriageTransitionError):
        triage.set_images_state(
            repository, [first_id, 999999], "finalized", action="approve"
        )
    assert repository.get_image(first_id)["state"] == "labeling"
    for state, image_id in ids.items():
        assert triage.audit_history(repository, image_id) == audits_before[
            state
        ]

    # Invalid target/action are rejected before any write.
    with pytest.raises(TriageError):
        triage.set_images_state(repository, [first_id], "checked")
    with pytest.raises(TriageTransitionError):
        triage.set_images_state(
            repository, [first_id], "finalized", action="bogus"
        )
    assert repository.get_image(first_id)["state"] == "labeling"


def test_transition_defaults_and_overrides(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, "labeling")
        triage.transition_images(repository, [image_id], "submit")
        entry = triage.audit_history(repository, image_id)[-1]
        assert entry["editor"] == "none"
        assert entry["reason"] == "submit"
        assert entry["source"] == "ui"

        triage.transition_images(
            repository,
            [image_id],
            "reopen",
            editor="张三",
            reason="returned by reviewer",
            source="batch",
        )
        entry = triage.audit_history(repository, image_id)[-1]
        assert entry["editor"] == "张三"
        assert entry["reason"] == "returned by reviewer"
        assert entry["source"] == "batch"
        assert entry["from_state"] == "review"
        assert entry["to_state"] == "labeling"
    finally:
        database.close()


def test_transition_batch_is_atomic_deduped_and_ordered(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        first = make_in_state(repository, "labeling", "images/a.png")
        second = make_in_state(repository, "labeling", "images/b.png")
        blocked = make_in_state(repository, "unlabeled", "images/c.png")
        before_audit = [
            (image_id, len(triage.audit_history(repository, image_id)))
            for image_id in (first, second, blocked)
        ]
        before_states = [
            triage.get_state(repository, image_id)
            for image_id in (first, second, blocked)
        ]

        # One illegal image fails the whole batch: nothing is written.
        with pytest.raises(TriageTransitionError):
            triage.transition_images(
                repository,
                [first, blocked],
                "submit",
                editor="alice",
                now="2026-12-27T05:00:00Z",
            )
        assert [
            triage.get_state(repository, image_id)
            for image_id in (first, second, blocked)
        ] == before_states
        assert [
            (image_id, len(triage.audit_history(repository, image_id)))
            for image_id in (first, second, blocked)
        ] == before_audit

        # Unknown image id also aborts the whole batch.
        with pytest.raises(TriageTransitionError):
            triage.transition_images(repository, [first, 999999], "submit")
        assert triage.get_state(repository, first) == "labeling"

        # Duplicate ids collapse, first-occurrence order is kept.
        results = triage.transition_images(
            repository,
            [second, first, second],
            "submit",
            editor="alice",
            now="2026-12-27T06:00:00Z",
        )
        assert [item["image_id"] for item in results] == [second, first]
        assert [item["to_state"] for item in results] == ["review", "review"]
        assert triage.get_state(repository, second) == "review"
        assert triage.get_state(repository, first) == "review"
        assert len(triage.audit_history(repository, second)) == 2
        assert len(triage.audit_history(repository, first)) == 2

        # Invalid action fails before touching any row.
        with pytest.raises(TriageTransitionError):
            triage.transition_images(repository, [first], "archive")
        assert triage.get_state(repository, first) == "review"

        # Empty input is a no-op.
        assert triage.transition_images(repository, [], "submit") == []
        assert triage.transition_images(repository, (), "submit") == []

        # Trashed images cannot be transitioned.
        repository.delete_image(blocked)
        with pytest.raises(TriageTransitionError):
            triage.transition_images(repository, [blocked], "submit")
        assert triage.get_state(repository, blocked) == "unlabeled"
    finally:
        database.close()


def test_transition_accepts_datetime_now(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, "labeling")
        moment = datetime(2026, 12, 27, 8, 30, tzinfo=timezone.utc)
        triage.transition_images(repository, [image_id], "submit", now=moment)
        entry = triage.audit_history(repository, image_id)[-1]
        assert entry["created_at"] == "2026-12-27T08:30:00.000Z"
    finally:
        database.close()


# --- add_image / initial state --------------------------------------------
def test_add_image_state_initial_audit_and_upsert(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        # Default: unlabeled, no audit row.
        default_id = repository.add_image("images/default.png")
        assert triage.get_state(repository, default_id) == "unlabeled"
        assert triage.audit_history(repository, default_id) == []

        # Explicit unlabeled is still the default: no initial audit.
        explicit_default = repository.add_image(
            "images/explicit.png", state="unlabeled"
        )
        assert triage.get_state(repository, explicit_default) == "unlabeled"
        assert triage.audit_history(repository, explicit_default) == []

        # Explicit non-default state writes one initial audit row.
        imported = repository.add_image(
            "images/imported.png",
            state="labeling",
            state_reason="inbox_transfer",
        )
        assert triage.get_state(repository, imported) == "labeling"
        history = triage.audit_history(repository, imported)
        assert len(history) == 1
        assert history[0]["from_state"] == ""
        assert history[0]["to_state"] == "labeling"
        assert history[0]["editor"] == ""
        assert history[0]["reason"] == "inbox_transfer"
        assert history[0]["source"] == "import"
        assert history[0]["rel_path"] == "images/imported.png"

        # Invalid state is rejected before any row is written.
        with pytest.raises(DatasetFormatError):
            repository.add_image("images/bad.png", state="checked")
        assert repository.find_image("images/bad.png") is None

        # Re-adding an existing image without state keeps its state.
        repository.add_image("images/imported.png", width=64, height=48)
        assert triage.get_state(repository, imported) == "labeling"
        assert len(triage.audit_history(repository, imported)) == 1

        # Explicit state on an existing row transitions it from the old state.
        repository.add_image(
            "images/imported.png",
            state="review",
            state_reason="transfer_keep",
        )
        assert triage.get_state(repository, imported) == "review"
        history = triage.audit_history(repository, imported)
        assert len(history) == 2
        assert history[-1]["from_state"] == "labeling"
        assert history[-1]["to_state"] == "review"
        assert history[-1]["reason"] == "transfer_keep"
        assert history[-1]["source"] == "import"
        assert repository.get_image(imported)["width"] == 64
    finally:
        database.close()


# --- audit history / append-only / recycle bin -----------------------------
def test_audit_history_order_limit_and_append_only(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, "labeling")
        # One content_saved row plus two transitions.
        triage.transition_images(
            repository,
            [image_id],
            "submit",
            now="2026-12-27T01:00:00Z",
        )
        triage.transition_images(
            repository,
            [image_id],
            "reopen",
            now="2026-12-27T02:00:00Z",
        )
        triage.transition_images(
            repository,
            [image_id],
            "submit",
            now="2026-12-27T03:00:00Z",
        )
        triage.transition_images(
            repository,
            [image_id],
            "approve",
            now="2026-12-27T04:00:00Z",
        )
        full = triage.audit_history(repository, image_id)
        assert [row["to_state"] for row in full] == [
            "labeling",
            "review",
            "labeling",
            "review",
            "finalized",
        ]
        assert [row["from_state"] for row in full[1:]] == [
            "labeling",
            "review",
            "labeling",
            "review",
        ]
        assert [row["id"] for row in full] == sorted(row["id"] for row in full)
        assert [row["created_at"] for row in full[1:]] == [
            "2026-12-27T01:00:00.000Z",
            "2026-12-27T02:00:00.000Z",
            "2026-12-27T03:00:00.000Z",
            "2026-12-27T04:00:00.000Z",
        ]
        assert triage.audit_history(repository, image_id, limit=2) == full[-2:]
        assert triage.audit_history(repository, image_id, limit=10) == full
        assert triage.audit_history(repository, image_id, limit=1) == full[-1:]
        assert triage.audit_history(repository, image_id, limit=0) == []
        with pytest.raises(TriageError):
            triage.audit_history(repository, image_id, limit=-1)
        with pytest.raises(TriageError):
            triage.audit_history(repository, image_id, limit="many")

        # The audit trail is append-only: no mutation helpers are exposed, and
        # reading it twice never rewrites rows.
        for name in (
            "update_audit",
            "delete_audit",
            "edit_audit",
            "remove_audit",
            "clear_audit",
        ):
            assert not hasattr(triage, name)
        rows_before = database.query(
            "SELECT * FROM image_state_audit ORDER BY id"
        )
        triage.audit_history(repository, image_id)
        rows_after = database.query(
            "SELECT * FROM image_state_audit ORDER BY id"
        )
        assert [dict(row) for row in rows_after] == [
            dict(row) for row in rows_before
        ]
    finally:
        database.close()


def test_audit_survives_soft_delete_restore_and_purge(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = make_in_state(repository, "review", "images/keep.png")
        history = triage.audit_history(repository, image_id)
        assert len(history) == 2

        # Soft delete / restore never touches the state or the audit trail.
        assert repository.delete_image(image_id) is True
        assert triage.get_state(repository, image_id) == "review"
        assert triage.audit_history(repository, image_id) == history
        assert repository.restore_image(image_id) is True
        assert triage.get_state(repository, image_id) == "review"
        assert triage.audit_history(repository, image_id) == history

        # Purge removes the image row (and its objects) but keeps the audit.
        assert repository.purge_image(image_id) is True
        assert repository.get_image(image_id, include_deleted=True) is None
        assert database.query_one(
            "SELECT COUNT(*) AS count FROM annotation_object "
            "WHERE image_id = ?",
            (image_id,),
        )["count"] == 0
        assert triage.audit_history(repository, image_id) == history
        assert database.query_one(
            "SELECT COUNT(*) AS count FROM image_state_audit "
            "WHERE image_id = ?",
            (image_id,),
        )["count"] == len(history)
        with pytest.raises(TriageError):
            triage.get_state(repository, image_id)
    finally:
        database.close()


def test_legacy_checked_and_object_review_status_are_independent(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        columns = {
            row["name"]
            for row in database.query("PRAGMA table_info(image_file)")
        }
        assert "checked" not in columns
        assert "state" in columns
        audit_columns = {
            row["name"]
            for row in database.query(
                "PRAGMA table_info(image_state_audit)"
            )
        }
        assert "checked" not in audit_columns

        # Object-level review_status is preserved across triage actions.
        repository.save_annotation(
            image_id,
            annotation(
                shapes=[
                    shape(
                        review_status="missed",
                        source="auto_labeling",
                        source_model="demo",
                    )
                ],
                flags={"checked": True},  # legacy JSON flag is just image flags
            ),
        )
        assert triage.get_state(repository, image_id) == "labeling"
        triage.transition_images(repository, [image_id], "submit")
        triage.transition_images(repository, [image_id], "approve")
        assert triage.get_state(repository, image_id) == "finalized"
        loaded = repository.load_annotation(image_id)
        assert loaded.shapes[0]["review_status"] == "missed"
        assert loaded.shapes[0]["source"] == "auto_labeling"
        # The legacy ``checked`` key never becomes a column or a state.
        row = database.query_one(
            "SELECT * FROM image_file WHERE id = ?", (image_id,)
        )
        assert "checked" not in row.keys()
        assert row["state"] == "finalized"
    finally:
        database.close()


def test_apply_content_change_direct_call(dataset_tmp):
    database, repository = make_repository(dataset_tmp)
    try:
        image_id = repository.add_image("images/a.png")
        with database.transaction():
            assert triage.apply_content_change(
                repository, image_id, None, annotation(shapes=[])
            ) is None
            assert triage.get_state(repository, image_id) == "unlabeled"
            result = triage.apply_content_change(
                repository,
                image_id,
                None,
                annotation(),
                editor="carol",
                now="2026-12-27T00:00:00Z",
            )
        assert result is not None
        assert result["from_state"] == "unlabeled"
        assert result["to_state"] == "labeling"
        assert result["editor"] == "carol"
        assert result["reason"] == "content_saved"
        assert result["source"] == "save_annotation"
        assert result["created_at"] == "2026-12-27T00:00:00.000Z"
        assert triage.get_state(repository, image_id) == "labeling"
        # Same content -> None; same target as current state -> None.
        with database.transaction():
            assert triage.apply_content_change(
                repository, image_id, annotation(), annotation()
            ) is None
            assert triage.apply_content_change(
                repository, image_id, None, annotation()
            ) is None
        assert len(triage.audit_history(repository, image_id)) == 1
        with pytest.raises(TriageError):
            triage.apply_content_change(
                repository, 999999, None, annotation()
            )
    finally:
        database.close()


def test_read_only_v4_database_reports_missing_state(dataset_tmp):
    """A read-only schema v4 DB cannot be migrated; triage fails clearly."""

    path = dataset_tmp / "old.db"
    database = DatasetDatabase.create(path, name="old")
    try:
        database.execute("DROP TABLE image_state_audit")
        database.execute("ALTER TABLE image_file DROP COLUMN state")
        database.execute("DELETE FROM schema_migration WHERE version >= 5")
        database.execute("PRAGMA user_version = 4")
    finally:
        database.close()

    read_only = DatasetDatabase.open(path, read_only=True)
    try:
        repository = DatasetRepository(read_only)
        assert repository._has_image_state is False
        with pytest.raises(TriageError):
            triage.get_state(repository, 1)
        with pytest.raises(TriageError):
            triage.audit_history(repository, 1)
        with pytest.raises(TriageError):
            triage.transition_images(repository, [1], "submit")
        with pytest.raises(TriageError):
            triage.unresolved_reminders(repository)
        with pytest.raises(TriageError):
            triage.reminder_summary(repository)
        # The read-only open must not have silently migrated/modified the DB.
        assert read_only.query_one("PRAGMA user_version")["user_version"] == 4
        assert not read_only.has_column("image_file", "state")
    finally:
        read_only.close()

    # Opening read-write migrates to current schema (v7).
    writable = DatasetDatabase.open(path)
    try:
        from anylabeling.services.dataset.schema import SCHEMA_VERSION

        assert writable.schema_version == SCHEMA_VERSION
        assert writable.has_column("image_file", "state")
    finally:
        writable.close()
