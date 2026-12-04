"""Seeded numbers, canonical rows, workloads and the reference model."""

from __future__ import annotations

import pyarrow as pa
import pytest

from tidewater.core.errors import UsageError
from tidewater.harness import canonical, workloads
from tidewater.harness.model import Model
from tidewater.harness.rng import SeededRng, derive_seed


def rows(keys: list[int], rev: int = 0, day: int = 0) -> pa.Table:
    return workloads.build_rows(keys, [rev] * len(keys), [day] * len(keys))


class TestRng:
    def test_same_seed_same_sequence(self) -> None:
        first = [SeededRng(7).next_u64() for _ in range(3)]
        a, b = SeededRng(7), SeededRng(7)
        assert [a.randint(0, 99) for _ in range(50)] == [b.randint(0, 99) for _ in range(50)]
        assert first[0] == first[1] == first[2]

    def test_different_seeds_differ(self) -> None:
        a, b = SeededRng(1), SeededRng(2)
        assert [a.next_u64() for _ in range(4)] != [b.next_u64() for _ in range(4)]

    def test_derived_seeds_depend_on_label(self) -> None:
        assert derive_seed(1, "writer") != derive_seed(1, "engine")
        assert derive_seed(1, "writer") == derive_seed(1, "writer")

    def test_ranges(self) -> None:
        rng = SeededRng(3)
        assert all(2 <= rng.randint(2, 5) <= 5 for _ in range(200))
        assert all(0.0 <= rng.random() < 1.0 for _ in range(200))
        assert not any(rng.percent(0) for _ in range(50))
        assert all(rng.percent(100) for _ in range(50))

    def test_choice_weighted_and_sample(self) -> None:
        rng = SeededRng(4)
        assert rng.choice(["a"]) == "a"
        assert {rng.weighted([("x", 1), ("y", 0)]) for _ in range(30)} == {"x"}
        picked = rng.sample(list(range(10)), 4)
        assert len(picked) == len(set(picked)) == 4
        assert sorted(rng.sample([1, 2], 5)) == [1, 2]

    def test_empty_inputs_are_usage_errors(self) -> None:
        rng = SeededRng(5)
        with pytest.raises(UsageError):
            rng.choice([])
        with pytest.raises(UsageError):
            rng.weighted([("x", 0)])
        with pytest.raises(UsageError):
            rng.randint(3, 2)


class TestCanonical:
    def test_canonicalize_sorts_and_orders_columns(self) -> None:
        table = rows([3, 1, 2])
        shuffled = table.select(list(reversed(table.column_names)))
        result = canonical.canonicalize(shuffled)
        assert result.schema.equals(canonical.CANONICAL_SCHEMA)
        assert result.column("k").to_pylist() == [1, 2, 3]

    def test_version_id_round_trip(self) -> None:
        assert canonical.split_version_id(canonical.version_id(12345, 7)) == (12345, 7)
        assert canonical.version_ids(rows([5], rev=2)).to_pylist() == [canonical.version_id(5, 2)]

    def test_equal_tables_have_empty_diff(self) -> None:
        table = canonical.canonicalize(rows([1, 2]))
        diff = canonical.diff_rows(table, table)
        assert diff.empty
        assert diff.describe() == "0 missing, 0 unexpected, 0 changed"

    def test_diff_reports_missing_unexpected_and_changed(self) -> None:
        expected = canonical.canonicalize(pa.concat_tables([rows([1, 2]), rows([3], rev=1)]))
        actual = canonical.canonicalize(pa.concat_tables([rows([2, 4]), rows([3], rev=0)]))
        diff = canonical.diff_rows(expected, actual)
        assert diff.missing == (1,)
        assert diff.unexpected == (4,)
        assert diff.changed == (3,)
        assert set(diff.extra_versions) == {canonical.version_id(4, 0), canonical.version_id(3, 0)}

    def test_duplicate_copy_is_a_change(self) -> None:
        expected = canonical.canonicalize(rows([1]))
        actual = canonical.canonicalize(pa.concat_tables([rows([1]), rows([1])]))
        assert canonical.diff_rows(expected, actual).changed == (1,)

    def test_rows_as_json(self) -> None:
        table = canonical.canonicalize(rows([1, 2, 3]))
        assert len(canonical.rows_as_json(table, limit=2)) == 2
        assert canonical.rows_as_json(table)[0]["k"] == "1"
        assert canonical.empty_table().num_rows == 0


class TestWorkloads:
    def test_build_rows_is_deterministic_and_typed(self) -> None:
        first = workloads.build_rows([1, 11, 22], [0, 1, 2], [0, 1, 2])
        second = workloads.build_rows([1, 11, 22], [0, 1, 2], [0, 1, 2])
        assert first.equals(second)
        assert first.column("name").to_pylist()[0] is not None
        assert first.column("name").to_pylist()[1:] == [None, None]
        assert workloads.day_ordinals(first).to_pylist() == [0, 1, 2]

    def test_a_new_revision_changes_the_row(self) -> None:
        assert not rows([1], rev=0).equals(rows([1], rev=1))

    def test_profiles(self) -> None:
        assert set(workloads.PROFILES) == {"microbatch", "cdc", "mixed"}
        assert workloads.profile_named("cdc").name == "cdc"
        with pytest.raises(UsageError):
            workloads.profile_named("nope")

    def test_schema_and_spec(self) -> None:
        schema = workloads.table_schema()
        assert [field.name for field in schema.fields] == list(canonical.COLUMNS)
        assert workloads.partition_spec().fields[0].name == workloads.PARTITION_FIELD_NAME


class TestModel:
    def test_append_delete_upsert(self) -> None:
        model = Model()
        model.apply_append(rows([1, 2, 3]), snapshot_id=10, step=0)
        model.apply_delete([2], snapshot_id=11, step=1)
        model.apply_upsert(rows([3], rev=1), snapshot_id=12, step=2)
        assert model.live_keys() == [1, 3]
        assert model.state_at(10).column("k").to_pylist() == [1, 2, 3]
        assert model.state_at(11).column("k").to_pylist() == [1, 3]
        assert model.state_at(None).num_rows == 0
        assert model.rows_for([3]).column("rev").to_pylist() == [1]
        assert model.snapshot_ids() == [10, 11, 12]
        assert model.step_of(11) == 1
        assert model.knows(12)
        assert not model.knows(99)

    def test_dead_versions_remember_their_step(self) -> None:
        model = Model()
        model.apply_append(rows([1, 2]), 10, 0)
        assert model.dead_steps([canonical.version_id(1, 0)]) == {}
        model.apply_delete([1], 11, 4)
        model.apply_upsert(rows([2], rev=1), 12, 6)
        dead = model.dead_steps([canonical.version_id(1, 0), canonical.version_id(2, 0), canonical.version_id(2, 1)])
        assert dead == {canonical.version_id(1, 0): 4, canonical.version_id(2, 0): 6}
        assert model.dead_steps([]) == {}

    def test_adopt_copies_the_parent_state(self) -> None:
        model = Model()
        model.apply_append(rows([1]), 10, 0)
        model.adopt(20, 10, 3)
        model.adopt(21, None, 4)
        assert model.state_at(20).equals(model.state_at(10))
        assert model.state_at(21).num_rows == 0

    def test_misuse_is_reported(self) -> None:
        model = Model()
        model.apply_append(rows([1]), 10, 0)
        with pytest.raises(UsageError):
            model.apply_append(rows([1]), 11, 1)
        with pytest.raises(UsageError):
            model.state_at(999)
