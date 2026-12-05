import pytest
from hypothesis import given
from hypothesis import strategies as st

from tidewater.core.errors import PathSafetyError, SafetyAbortError
from tidewater.iceberg.paths import PathGuard, is_inside, nested_tables, normalize_location, unsafe_spelling


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/w/t/a.parquet", "file:///w/t/a.parquet"),
        ("file:/w/t/a.parquet", "file:///w/t/a.parquet"),
        ("file:///w/t/a.parquet", "file:///w/t/a.parquet"),
        ("file://localhost/w/t/a.parquet", "file:///w/t/a.parquet"),
        ("FILE:///w//t///a.parquet", "file:///w/t/a.parquet"),
        ("s3://bucket/t/a.parquet", "s3://bucket/t/a.parquet"),
        ("s3a://bucket/t/a.parquet", "s3://bucket/t/a.parquet"),
        ("s3n://bucket/t/a.parquet", "s3://bucket/t/a.parquet"),
        ("S3A://bucket/t/a.parquet", "s3://bucket/t/a.parquet"),
        ("s3://bucket", "s3://bucket"),
        ("s3://bucket/t//a", "s3://bucket/t//a"),
        ("gs://bucket/t/a", "gs://bucket/t/a"),
        ("abfss://fs@account.dfs.core.windows.net/t/a", "abfss://fs@account.dfs.core.windows.net/t/a"),
    ],
)
def test_normalize_location(raw: str, expected: str) -> None:
    assert normalize_location(raw) == expected


@pytest.mark.parametrize(
    "bad", ["", "relative/path", "data/a.parquet", "s3:/bucket/key", "s3:///key", "file:x", "file://remote/x"]
)
def test_normalize_location_refuses_what_it_cannot_place(bad: str) -> None:
    with pytest.raises(PathSafetyError):
        normalize_location(bad)


def test_equal_local_forms_compare_equal() -> None:
    assert normalize_location("file:///x") == normalize_location("file:/x") == normalize_location("/x")


def test_guard_accepts_locations_inside_the_table() -> None:
    guard = PathGuard("s3://b/warehouse/t/")
    assert guard.root == "s3://b/warehouse/t"
    assert guard.check("s3a://b/warehouse/t/data/a.parquet") == "s3://b/warehouse/t/data/a.parquet"
    local = PathGuard("/w/t")
    assert local.check("file:/w/t/metadata/v1.json") == "file:///w/t/metadata/v1.json"


@pytest.mark.parametrize(
    "bad",
    [
        "s3://b/t/../other/a.parquet",
        "s3://b/t/data/../../other/a",
        "s3://b/t/./a",
        "s3://other/t/a.parquet",
        "gs://b/t/a.parquet",
        "s3://b/t1/a.parquet",
        "s3://b/t",
        "s3://b/t/",
        "s3://b/a.parquet",
        "file:///b/t/a.parquet",
        "not-a-location",
        "s3://b/t/data/a.parquet/",
        "s3://b/t/data/a.parquet//",
        "s3://b/t/%2e%2e/other/a",
        "s3://b/t/%2E%2E/other/a",
        "s3://b/t/a%2fb",
        "s3://b/t/a%5Cb",
        "s3://b/t/a\x00b",
        "s3://b/t/a\nb",
        "s3://b/t/a\x7f",
    ],
)
def test_guard_refuses_unsafe_locations(bad: str) -> None:
    guard = PathGuard("s3://b/t")
    with pytest.raises(PathSafetyError) as raised:
        guard.check(bad)
    assert isinstance(raised.value, SafetyAbortError)


def test_unsafe_spelling_names_the_reason() -> None:
    assert unsafe_spelling("s3://b/t/a.parquet") is None
    assert unsafe_spelling("s3://b/t/a b%20c.parquet") is None
    assert unsafe_spelling("s3://b/t/a/") == "ends with a slash, so it names no file"
    assert unsafe_spelling("s3://b/t/%2e") == "contains a percent-encoded dot or slash"
    assert unsafe_spelling("s3://b/t/a\tb") == "contains a control character"
    with pytest.raises(PathSafetyError, match="ends with a slash"):
        PathGuard("/w/t").check("file:///w/t/data/x.parquet/")


def test_prefix_match_is_on_a_segment_boundary() -> None:
    assert not is_inside("s3://b/t1/x", "s3://b/t")
    assert is_inside("s3://b/t/x", "s3://b/t")
    assert not is_inside("s3://b/t", "s3://b/t")


def test_guard_refuses_unsafe_table_locations() -> None:
    for bad in ("s3://b/t/../u", "s3://b", "s3://b/", "/", "relative"):
        with pytest.raises(PathSafetyError):
            PathGuard(bad)


def test_nested_tables_reports_prefix_relations_in_both_directions() -> None:
    others = {
        "db.self": "s3://b/w/db/t",
        "db.child": "s3a://b/w/db/t/inner",
        "db.parent": "s3://b/w/db/",
        "db.twin": "s3n://b/w/db/t/",
        "db.sibling": "s3://b/w/db/t1",
        "db.elsewhere": "s3://other/w/db/t",
    }
    assert nested_tables("s3://b/w/db/t", others, own_identifier="db.self") == ["db.child", "db.parent", "db.twin"]
    assert nested_tables("s3://b/w/db/t", others) == ["db.child", "db.parent", "db.self", "db.twin"]
    assert nested_tables("s3://b/w/db/t1", others, own_identifier="db.sibling") == ["db.parent"]
    assert nested_tables("s3://b/w/alone", {"db.x": "s3://b/w/db/x"}) == []


_SEGMENT = st.text(alphabet="abcXYZ019_-=", min_size=1, max_size=6)


@given(root=st.lists(_SEGMENT, min_size=1, max_size=3), tail=st.lists(_SEGMENT, min_size=1, max_size=4))
def test_every_location_under_the_table_passes_and_its_dotdot_form_fails(root: list[str], tail: list[str]) -> None:
    table = "s3://bucket/" + "/".join(root)
    guard = PathGuard(table)
    inside = table + "/" + "/".join(tail)
    assert guard.check(inside) == inside
    with pytest.raises(PathSafetyError):
        guard.check(table + "/../" + "/".join(tail))
    with pytest.raises(PathSafetyError):
        guard.check(table + "x/" + "/".join(tail))
