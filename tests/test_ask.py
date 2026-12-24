"""Tests for the overview natural-language data assistant."""

import json
import sqlite3

import pytest

from nhl_tracker.ask import (
    AskError,
    LLMUnavailable,
    ask_question,
    execute_readonly_query,
    llm_status,
    resolve_client,
    schema_block,
)


class FakeClient:
    provider = "fake"
    label = "Fake LLM"
    model = "fake-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, messages):
        self.calls.append([dict(message) for message in messages])
        if not self.responses:
            raise AssertionError("FakeClient ran out of responses")
        response = self.responses.pop(0)
        return response if isinstance(response, str) else json.dumps(response)


@pytest.fixture()
def sample_db(tmp_path):
    path = tmp_path / "sample.db"
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE people (id INTEGER, name TEXT, birth_date TEXT)")
    connection.executemany(
        "INSERT INTO people VALUES (?, ?, ?)",
        [
            (1, "Alex", "2000-02-10"),
            (2, "Blake", "2000-08-20"),
        ],
    )
    connection.commit()
    connection.close()
    return path


def test_read_only_query_guard_and_execution(sample_db):
    result = execute_readonly_query(sample_db, "SELECT COUNT(*) AS n FROM people;")
    assert result["columns"] == ["n"]
    assert result["rows"] == [[2]]
    assert result["truncated"] is False

    cte = execute_readonly_query(sample_db, "WITH x AS (SELECT name FROM people) SELECT name FROM x ORDER BY name")
    assert cte["rows"] == [["Alex"], ["Blake"]]

    for bad_sql in (
        "UPDATE people SET name = 'x'",
        "DELETE FROM people",
        "PRAGMA table_info(people)",
        "SELECT 1; DROP TABLE people",
        "WITH x AS (SELECT 1) INSERT INTO people VALUES (3, 'C', '2001-01-01')",
        "SELECT readfile('/etc/passwd')",
    ):
        with pytest.raises(AskError):
            execute_readonly_query(sample_db, bad_sql)

    with sqlite3.connect(sample_db) as connection:
        assert connection.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 2


def test_schema_block_lists_tables_columns_and_counts(sample_db):
    block = schema_block(sample_db)
    assert "TABLE people (2 rows): id, name, birth_date" in block


def test_ask_question_runs_sql_and_answers_from_results(sample_db):
    llm = FakeClient(
        [
            {"action": "sql", "sql": "SELECT COUNT(*) AS n FROM people"},
            {"action": "answer", "answer": "There are 2 people in the table."},
        ]
    )
    result = ask_question(sample_db, "How many people are in the table?", client=llm)
    assert result["status"] == "answered"
    assert result["answer"] == "There are 2 people in the table."
    assert result["queries"][0]["sql"] == "SELECT COUNT(*) AS n FROM people"
    assert result["queries"][0]["rows"] == [[2]]
    assert result["provider"] == "fake"
    assert len(llm.calls) == 2
    observation = llm.calls[1][-1]["content"]
    assert "row_count_returned: 1" in observation
    assert "[[2]]" in observation


def test_ask_question_returns_unable_without_fabricating(sample_db):
    llm = FakeClient(
        [
            {
                "action": "unable",
                "reason": "Birth dates are missing for many people.",
            }
        ]
    )
    result = ask_question(sample_db, "What share were born in January?", client=llm)
    assert result["status"] == "unable"
    assert result["answer"] == "Unable to determine."
    assert "missing" in result["reason"]
    assert result["queries"] == []


def test_ask_question_recovers_from_sql_error(sample_db):
    llm = FakeClient(
        [
            {"action": "sql", "sql": "SELECT missing_column FROM people"},
            {"action": "sql", "sql": "SELECT COUNT(*) AS n FROM people"},
            {"action": "answer", "answer": "There are 2 people."},
        ]
    )
    result = ask_question(sample_db, "How many people?", client=llm)
    assert result["status"] == "answered"
    assert len(result["queries"]) == 1
    assert "SQL error" in llm.calls[1][-1]["content"]


def test_ask_question_requires_a_query_before_answering(sample_db):
    llm = FakeClient(
        [
            {"action": "answer", "answer": "There are 100 people."},
            {"action": "sql", "sql": "SELECT COUNT(*) AS n FROM people"},
            {"action": "answer", "answer": "There are 2 people."},
        ]
    )
    result = ask_question(sample_db, "How many people?", client=llm)
    assert result["status"] == "answered"
    assert result["answer"] == "There are 2 people."
    assert len(result["queries"]) == 1
    assert "must run at least one SQL query" in llm.calls[1][-1]["content"]


def test_ask_question_returns_unable_when_provider_missing(sample_db, monkeypatch):
    def _unavailable():
        raise LLMUnavailable("No provider configured.")

    monkeypatch.setattr("nhl_tracker.ask.resolve_client", _unavailable)
    result = ask_question(sample_db, "How many people?")
    assert result["status"] == "unable"
    assert result["answer"] == "Unable to determine."
    assert "No provider configured" in result["reason"]


def test_ask_question_handles_fenced_json_and_query_limit(sample_db):
    llm = FakeClient(
        [
            '```json\n{"action":"sql","sql":"SELECT COUNT(*) FROM people"}\n```',
            {"action": "sql", "sql": "SELECT COUNT(*) FROM people"},
        ]
    )
    result = ask_question(sample_db, "How many people?", client=llm, max_steps=2)
    assert result["status"] == "unable"
    assert "query limit" in result["reason"]


def test_resolve_client_openai_env_and_disabled(monkeypatch):
    monkeypatch.setenv("PUCKLAB_LLM_PROVIDER", "openai")
    monkeypatch.setenv("PUCKLAB_LLM_API_KEY", "test-key")
    monkeypatch.setenv("PUCKLAB_LLM_MODEL", "test-model")
    monkeypatch.setenv("PUCKLAB_LLM_BASE_URL", "http://127.0.0.1:9/v1")
    client = resolve_client()
    assert client.provider == "openai"
    assert client.model == "test-model"

    monkeypatch.setenv("PUCKLAB_LLM_PROVIDER", "none")
    status = llm_status()
    assert status["available"] is False
    assert "disabled" in status["detail"]


def test_question_text_validation(sample_db):
    client = FakeClient([])
    with pytest.raises(AskError):
        ask_question(sample_db, "   ", client=client)
    with pytest.raises(AskError):
        ask_question(sample_db, "x" * 501, client=client)
