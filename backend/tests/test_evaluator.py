from app.services import evaluator


def test_evaluate_all_present():
    result = evaluator.evaluate_results(
        {"a": {"result": "ok"}, "b": {"result": "ok"}}, ["criterion"]
    )
    assert result["ok"] is True
    assert result["score"] == 1.0
    assert result["gaps"] == []
    assert result["acceptance"] == ["criterion"]


def test_evaluate_reports_gaps():
    result = evaluator.evaluate_results(
        {"a": {"result": "ok"}, "b": {"error": "boom"}, "c": {"task": "c"}}
    )
    assert result["ok"] is False
    assert result["gaps"] == ["b", "c"]
    assert result["score"] == 0.333


def test_evaluate_empty_results_is_not_ok():
    result = evaluator.evaluate_results({})
    assert result["ok"] is False
    assert result["score"] == 0.0
