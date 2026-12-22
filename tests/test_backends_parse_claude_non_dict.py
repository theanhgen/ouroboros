import pytest

from src.ouroboros.backends import CLIBackendError, parse_claude_output

@pytest.mark.parametrize(
    "stdout",
    ["[]", "null", "42", '"hello"'],
)
def test_parse_claude_output_non_dict_raises_cli_backend_error(stdout):
    with pytest.raises(CLIBackendError):
        parse_claude_output(stdout)
