import importlib
import importlib.util


def test_dataset_contains_four_unique_representative_cases() -> None:
    spec = importlib.util.find_spec("evaluation.dataset")
    assert spec is not None, "需要实现 evaluation.dataset"
    dataset = importlib.import_module("evaluation.dataset")

    cases = dataset.EVALUATION_CASES

    assert len(cases) == 4
    assert len({case.case_id for case in cases}) == 4
    assert {case.category for case in cases} == {
        "tool_success",
        "tool_rejection",
        "missing_information",
        "no_tool",
    }
    assert dataset.get_case("real-order-status-001").expected_tool.name == "query_order"
    assert dataset.get_case("order-status-not-found-001").expected_observation.code == "NOT_FOUND"
    missing_number = dataset.get_case("order-status-missing-number-001")
    assert missing_number.expected_tool.call_count == 0
    assert missing_number.input.startswith("不要查询数据库")
    assert dataset.get_case("greeting-no-tool-001").expected_tool.call_count == 0


def test_dataset_case_ids_are_required_and_lookup_rejects_unknown_id() -> None:
    spec = importlib.util.find_spec("evaluation.dataset")
    assert spec is not None, "需要实现 evaluation.dataset"
    dataset = importlib.import_module("evaluation.dataset")

    try:
        dataset.get_case("missing-case")
    except KeyError as exc:
        assert "missing-case" in str(exc)
    else:
        raise AssertionError("未知 case_id 必须抛出 KeyError")
