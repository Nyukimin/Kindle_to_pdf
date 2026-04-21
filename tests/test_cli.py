from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from kindle_capture.cli import app
from kindle_capture.pipeline import BookAlreadyExistsError

runner = CliRunner()


class TestInfo:
    def test_info_runs_and_prints_paths(self):
        result = runner.invoke(app, ["info"])
        assert result.exit_code == 0
        assert "project_root" in result.stdout
        assert "storage_state_file" in result.stdout
        assert "page_turn_key" in result.stdout


class TestCaptureCommand:
    def test_calls_run_capture_with_args(self, tmp_path):
        with patch("kindle_capture.cli.run_capture") as mock_run:
            mock_run.return_value = tmp_path / "book.md"
            (tmp_path / "book.md").write_text("ok")
            result = runner.invoke(app, ["capture", "B0XYZ", "--slug", "my_slug"])

        assert result.exit_code == 0
        assert mock_run.called
        args, kwargs = mock_run.call_args
        assert kwargs.get("asin") == "B0XYZ" or "B0XYZ" in args
        assert kwargs.get("slug") == "my_slug" or "my_slug" in args

    def test_headed_is_default(self):
        with patch("kindle_capture.cli.run_capture") as mock_run:
            mock_run.return_value = Path("dummy.md")
            runner.invoke(app, ["capture", "B0X"])
        args, kwargs = mock_run.call_args
        assert kwargs.get("headless") is False

    def test_headless_flag(self):
        with patch("kindle_capture.cli.run_capture") as mock_run:
            mock_run.return_value = Path("dummy.md")
            runner.invoke(app, ["capture", "B0X", "--headless"])
        args, kwargs = mock_run.call_args
        assert kwargs.get("headless") is True

    def test_existing_book_returns_exit_2(self):
        with patch("kindle_capture.cli.run_capture") as mock_run:
            mock_run.side_effect = BookAlreadyExistsError("already exists")
            result = runner.invoke(app, ["capture", "B0X", "--slug", "dup"])
        assert result.exit_code == 2
        assert "[NG]" in result.stdout or "[NG]" in (result.stderr or "")

    def test_general_error_returns_exit_1(self):
        with patch("kindle_capture.cli.run_capture") as mock_run:
            mock_run.side_effect = RuntimeError("boom")
            result = runner.invoke(app, ["capture", "B0X"])
        assert result.exit_code == 1


class TestLoginCommand:
    def test_login_calls_run_login_flow(self, tmp_path):
        with patch("kindle_capture.cli.run_login_flow") as mock_login:
            mock_login.return_value = tmp_path / "storage_state.json"
            result = runner.invoke(app, ["login"])
        assert result.exit_code == 0
        assert mock_login.called
        assert "[OK]" in result.stdout
