"""Test execution -- runs pytest and returns structured results."""

import hashlib
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .config import SafetyConfig
from .nightcrew import target as crew

_COVERAGE_PATTERN = re.compile(r"\s*TOTAL\s+\d+\s+\d+\s+(\d+(?:\.\d+)?)%")
log = logging.getLogger(__name__)

@dataclass
class FailureDetail:
    test_name: str
    file: str
    line: Optional[int]
    message: str
    traceback: str

@dataclass
class RunnerOutcome:
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    failure_details: List[FailureDetail] = field(default_factory=list)
    stdout: str = ""
    returncode: int = 0
    coverage_percent: Optional[float] = None

    @property
    def success(self) -> bool:
        # Fail closed when nothing executed: pytest exits 0 when every
        # collected test is skipped, and a run with zero passed tests cannot
        # validate anything (#147).
        return (
            self.returncode == 0 and self.failed == 0 and self.errors == 0
            and self.passed > 0
        )

    @property
    def total(self) -> int:
        return self.passed + self.failed + self.errors + self.skipped

    def summary(self) -> str:
        cov = f", coverage={self.coverage_percent}%" if self.coverage_percent is not None else ""
        return (
            f"{self.passed} passed, {self.failed} failed, "
            f"{self.skipped} skipped, "
            f"{self.errors} errors (returncode={self.returncode}){cov}"
        )

    def cluster_failures_by_root_cause(self) -> Dict[str, Dict]:
        """
        Group failures by fault category (file, error type, line range) with associated tracebacks.
        
        Returns:
            A dictionary mapping categories to their failure information:
            {
                "file:error_type:line_range": {
                    "file": "normalized_file_path",
                    "error_type": "normalized_error_type",
                    "line_range": "start-end" or "single_line",
                    "failures": [
                        {
                            "test_name": str,
                            "file": str,
                            "line": Optional[int],
                            "message": str,
                            "traceback": str
                        },
                        ...
                    ],
                    "count": int
                },
                ...
            }
            The dictionary is sorted by frequency (highest count first) to enable
            identification of most likely fault categories for smarter retries.
        """
        # Handle edge case: no failures
        if not self.failure_details:
            return {}
        
        # Step 1: Extract failures from input
        failures = self.failure_details
        
        # Step 2: Initialize result structure
        clustered: Dict[str, Dict] = {}
        
        # Step 3: Process each failure
        for failure in failures:
            # Step 3a: Extract and normalize error type from message
            error_type = _extract_error_type(failure.message)
            
            # Step 3b: Normalize file path
            normalized_file = _normalize_file_path(failure.file)
            
            # Step 3c: Create line range string
            line_range = _create_line_range(failure.line)
            
            # Step 3d: Create category key
            category_key = f"{normalized_file}:{error_type}:{line_range}"
            
            # Step 3e: Initialize category entry if not exists
            if category_key not in clustered:
                clustered[category_key] = {
                    "file": normalized_file,
                    "error_type": error_type,
                    "line_range": line_range,
                    "failures": [],
                    "count": 0
                }
            
            # Step 3f: Add failure to category
            clustered[category_key]["failures"].append({
                "test_name": failure.test_name,
                "file": failure.file,
                "line": failure.line,
                "message": failure.message,
                "traceback": failure.traceback
            })
            clustered[category_key]["count"] += 1
        
        # Step 4: Sort clusters by frequency (descending order) - RANKING CLUSTERS
        sorted_clustered = dict(
            sorted(clustered.items(), key=lambda item: item[1]["count"], reverse=True)
        )
        
        # Step 5: Return clustered results
        return sorted_clustered

    def test_failure_triage(self) -> Dict[str, Dict]:
        """
        Cluster failing tests by root-cause signals and provide ranked fault categories
        with next experiment recommendations.
        
        This method groups failures by fault category (file, error type, line range) 
        and returns them sorted by frequency to identify the most common fault patterns
        for smarter retry strategies.
        
        Returns:
            A dictionary mapping categories to their failure information:
            {
                "file:error_type:line_range": {
                    "file": "normalized_file_path",
                    "error_type": "normalized_error_type",
                    "line_range": "start-end" or "single_line",
                    "failures": [
                        {
                            "test_name": str,
                            "file": str,
                            "line": Optional[int],
                            "message": str,
                            "traceback": str
                        },
                        ...
                    ],
                    "count": int
                },
                ...
            }
            Categories are sorted by frequency (highest count first) to enable
            identification of most likely fault categories for smarter retries.
        """
        return self.cluster_failures_by_root_cause()


def _is_special_file_reference(file_path: str) -> bool:
    """
    Check if a file path is a Python special reference that shouldn't be treated as a real file.
    
    Special references include:
    - <string>, <stdin>, <module>
    - <frozen ...> patterns (importlib internals)
    - Any path starting with '<' and ending with '>'
    
    Args:
        file_path: The file path to check
        
    Returns:
        True if the path is a special reference, False otherwise
    """
    if not file_path:
        return False
    
    # Check for angle-bracket special references
    if file_path.startswith('<') and file_path.endswith('>'):
        return True
    
    return False


def _parse_location_from_string(location_string: str, source: str = "") -> tuple[Optional[str], Optional[int]]:
    """
    Parse location information from a string containing file/line information.
    
    This helper function extracts file paths and line numbers from various formats:
    - 'file:line' patterns (e.g., 'src/test.py:42')
    - 'File "filename", line N' patterns from tracebacks
    - Error messages that contain location information
    
    Special Python references like <string>, <stdin>, <module>, <frozen importlib._bootstrap>
    are skipped in favor of real file paths.
    
    Args:
        location_string: The string to parse for location information
        source: Optional source label ('message' or 'traceback') for context
        
    Returns:
        Tuple containing (file_path, line_number):
        - file_path: Extracted file path (may be None if not found)
        - line_number: Extracted line number (may be None if not found)
    """
    if not location_string:
        return (None, None)
    
    # Pattern 1: file:line format (most common in failure messages)
    file_line_pattern = r'(?:^|\s)([/\w\.-]+)\.(\w+):(\d+)'
    for match in re.finditer(file_line_pattern, location_string):
        file_path = match.group(1) + '.' + match.group(2)
        line_number = int(match.group(3))
        if not _is_special_file_reference(file_path):
            return (file_path, line_number)
    
    # Pattern 2: File "filename", line N format (from Python tracebacks)
    file_line_traceback_pattern = r'File\s+"([^"]+)",\s*line\s+(\d+)'
    for match in re.finditer(file_line_traceback_pattern, location_string):
        file_path = match.group(1)
        line_number = int(match.group(2))
        if not _is_special_file_reference(file_path):
            return (file_path, line_number)
    
    # Pattern 3: file:line format with .py extension
    file_line_py_pattern = r'(?:^|\s)([/\w\.-]+):(\d+)'
    for match in re.finditer(file_line_py_pattern, location_string):
        file_path = match.group(1)
        line_number = int(match.group(2))
        if not _is_special_file_reference(file_path):
            return (file_path, line_number)
    
    # Pattern 4: Extract file path and line from error messages with context
    # Look for patterns like: in file.py line 42, etc.
    context_pattern = r'(?:in|at)\s+([/\w\.-]+)\s+(?:line|on)?\s*(\d+)'
    for match in re.finditer(context_pattern, location_string, re.IGNORECASE):
        file_path = match.group(1)
        line_number = int(match.group(2))
        if not _is_special_file_reference(file_path):
            return (file_path, line_number)
    
    return (None, None)


def extract_failure_location(failure_detail: FailureDetail) -> tuple[str, Optional[int], str]:
    """
    Extract structured failure location information from a FailureDetail object.
    
    This helper function parses failure detail strings and returns structured
    (file_path, line_number, traceback) tuples while preserving all existing
    traceback data in the RunnerOutcome.failure_details.
    
    The function attempts to extract location information from multiple sources:
    1. The failure_detail.message field for 'file:line' patterns
    2. The failure_detail.traceback field for 'File "...", line N' patterns
    3. Falls back to the original file/line attributes from the FailureDetail object
    
    Args:
        failure_detail: FailureDetail object containing failure information
        
    Returns:
        Tuple containing (file_path, line_number, traceback):
        - file_path: String representation of the file where failure occurred
        - line_number: Optional integer line number where failure occurred
        - traceback: Full traceback string from the failure
        
    Examples:
        >>> failure = FailureDetail(
        ...     test_name="test_example",
        ...     file="src/ouroboros/test_runner.py",
        ...     line=42,
        ...     message="AssertionError: expected 5 got 3",
        ...     traceback="Traceback (most recent call last):\\n  File ...\\nAssertionError: expected 5 got 3"
        ... )
        >>> file_path, line_number, traceback = extract_failure_location(failure)
        >>> file_path
        'src/ouroboros/test_runner.py'
        >>> line_number
        42
        >>> traceback.startswith('Traceback (most recent call last):')
        True
    """
    # First, try to extract location from the failure message
    parsed_file, parsed_line = _parse_location_from_string(failure_detail.message, "message")
    
    # If message doesn't have location, try the traceback
    if not parsed_file or parsed_line is None:
        tb_file, tb_line = _parse_location_from_string(failure_detail.traceback, "traceback")
        if tb_file:
            parsed_file = tb_file
        if tb_line is not None:
            parsed_line = tb_line
    
    # If we found location info from message/traceback, use it; otherwise use original
    if parsed_file:
        file_path = parsed_file
    else:
        file_path = failure_detail.file
    
    if parsed_line is not None:
        line_number = parsed_line
    else:
        line_number = failure_detail.line
    
    # Always preserve the full traceback data
    traceback = failure_detail.traceback
    
    return (file_path, line_number, traceback)


def _extract_error_type(message: str) -> str:
    """
    Extract normalized error type from failure message.
    
    Args:
        message: The failure message
        
    Returns:
        Normalized error type string
    """
    if not message:
        return "Unknown"
    
    # Convert to lowercase for case-insensitive matching
    lower_msg = message.lower()
    
    # Priority 1: Standard Python error types (PascalCase). First, because the
    # words below also turn up inside messages: "TypeError: benchmark() failed"
    standard_errors = [
        "AssertionError", "TypeError", "ValueError", "ImportError", "KeyError",
        "AttributeError", "SyntaxError", "NameError", "IndexError", "TimeoutError",
        "ConnectionError", "OSError", "PermissionError", "FileNotFoundError",
        "NotImplementedError", "RuntimeError", "StopIteration", "StopAsyncIteration",
        "MemoryError", "OverflowError", "ZeroDivisionError", "RecursionError",
        "NotADirectoryError", "IsADirectoryError", "BlockingIOError", "ChildProcessError",
        "BrokenPipeError", "ConnectionAbortedError", "ConnectionRefusedError",
        "ConnectionResetError", "FileExistsError", "InterruptedError", "ProcessLookupError"
    ]
    
    for error_type in standard_errors:
        if error_type.lower() in lower_msg:
            return error_type
    
    # Priority 2: Framework-specific errors
    pytest_patterns = {
        "xfail": "ExpectedFailure",
        "xpass": "UnexpectedSuccess",
        "skip": "SkipTest",
        "skipif": "SkipTest",
        "mark": "MarkError",
        "parametrize": "ParameterError",
        "pytest.raises": "PytestRaisesError",
        "pytest.approx": "PytestApproxError",
        "pytest.importorskip": "PytestImportOrSkipError",
    }
    
    for pattern, error_type in pytest_patterns.items():
        if pattern in lower_msg:
            return error_type
    
    # Priority 3: Warning types (PascalCase with Warning suffix)
    warning_types = [
        "DeprecationWarning", "UserWarning", "ResourceWarning", "SyntaxWarning",
        "FutureWarning", "ImportWarning", "RuntimeWarning", "BufferWarning"
    ]
    
    for warning in warning_types:
        if warning.lower() in lower_msg:
            return warning
    
    # Priority 4: Content-based error detection
    # Assertion-related patterns
    assertion_patterns = [
        "assertion", "assert", "expected", "actual", "mismatch",
        "not equal", "not in", "not contain", "should be", "should not be",
        "must be", "must not be", "should equal", "should not equal"
    ]
    for pattern in assertion_patterns:
        if pattern in lower_msg:
            return "AssertionError"
    
    # Type-related patterns
    type_patterns = [
        "type", "type mismatch", "wrong type", "expected type", "got type"
    ]
    for pattern in type_patterns:
        if pattern in lower_msg:
            return "TypeError"
    
    # Value-related patterns
    value_patterns = [
        "value", "invalid value", "wrong value", "expected value", "got value"
    ]
    for pattern in value_patterns:
        if pattern in lower_msg:
            return "ValueError"
    
    # Import-related patterns
    import_patterns = [
        "import", "cannot import", "no module named", "import error", "import failed"
    ]
    for pattern in import_patterns:
        if pattern in lower_msg:
            return "ImportError"
    
    # Key-related patterns
    key_patterns = [
        "key", "key error", "missing key", "invalid key", "no such key"
    ]
    for pattern in key_patterns:
        if pattern in lower_msg:
            return "KeyError"
    
    # Attribute-related patterns
    attr_patterns = [
        "attribute", "attribute error", "no attribute", "missing attribute", "invalid attribute"
    ]
    for pattern in attr_patterns:
        if pattern in lower_msg:
            return "AttributeError"
    
    # Name-related patterns
    name_patterns = [
        "name", "name error", "undefined name", "name not defined"
    ]
    for pattern in name_patterns:
        if pattern in lower_msg:
            return "NameError"
    
    # Syntax-related patterns
    syntax_patterns = [
        "syntax", "syntax error", "invalid syntax", "parse error"
    ]
    for pattern in syntax_patterns:
        if pattern in lower_msg:
            return "SyntaxError"
    
    # Priority 5: Enhanced "Failed requiring" handling
    failed_requiring_patterns = [
        r'failed requiring',
        r'failed requiring that',
        r'failed requiring to',
        r'failed requiring the',
        r'failed to require',
        r'failed while requiring'
    ]
    for pattern in failed_requiring_patterns:
        if re.search(pattern, lower_msg):
            return "AssertionError"
    
    # Priority 6: Generic error patterns (handled after specific patterns)
    if "error:" in lower_msg:
        error_desc = re.search(r'error:\s*(.+)', message, re.IGNORECASE)
        if error_desc:
            words = error_desc.group(1).strip().split()
            if words:
                stop_words = {"the", "and", "or", "in", "on", "at", "to", "for", "with", "by", "of", "from"}
                for word in words:
                    word_clean = re.sub(r'[^\w]', '', word)
                    if word_clean and word_clean.lower() not in stop_words and len(word_clean) > 2:
                        return word_clean.title()
        return "Error"
    
    # Priority 7: Fallback mechanism (extract first meaningful word)
    skip_words = {"error", "exception", "warning", "traceback", "file", "test", "test", "failed", "requiring"}
    words = message.split()
    for word in words:
        word = re.sub(r'[^\w]', '', word)
        if word and word.lower() not in skip_words and len(word) > 2:
            return word.title()
    
    return "Unknown"


def _normalize_file_path(file_path: str) -> str:
    """
    Normalize file path for consistent categorization.
    
    Args:
        file_path: Original file path
        
    Returns:
        Normalized file path
    """
    if not file_path:
        return "unknown"
    
    # Convert to Path object
    path = Path(file_path)
    
    # Get absolute path to handle both absolute and relative paths consistently
    try:
        absolute_path = path.resolve()
    except:
        absolute_path = path
    
    # Get path components using Path.parts for cross-platform consistency
    parts = absolute_path.parts
    
    # Find 'src/ouroboros' sequence and keep only parts AFTER it
    # This ensures identical logical test failures are grouped together
    # regardless of OS path separators or whether the path is absolute/relative
    start_index = None
    for i in range(len(parts) - 1):
        if parts[i] == 'src' and parts[i + 1] == 'ouroboros':
            start_index = i + 2  # Start after 'src/ouroboros'
            break
    
    if start_index is not None and start_index < len(parts):
        # Keep only the parts after 'src/ouroboros'
        filtered_parts = parts[start_index:]
    else:
        # Fallback: keep all parts if 'src/ouroboros' not found
        filtered_parts = parts
    
    # Join filtered parts with dots for consistent categorization
    normalized = '.'.join(filtered_parts)
    
    # Remove .py extension for cleaner file identification
    if normalized.endswith('.py'):
        normalized = normalized[:-3]
    
    # If normalization resulted in empty string, return "unknown"
    if not normalized:
        return "unknown"
    
    return normalized


def _create_line_range(line: Optional[int]) -> str:
    """
    Create a line range string from a single line number.
    
    Args:
        line: Line number or None
        
    Returns:
        Line range string (e.g., "10-15" or "42")
    """
    if line is None:
        return "unknown"
    
    # The function currently handles single line numbers.
    # For ranges, additional context would be needed from failure details
    return str(line)


# A run of "E   " lines is one exception as pytest prints it.
_ERROR_BLOCK_RE = re.compile(r"^E(?:[ \t].*)?(?:\nE(?:[ \t].*)?)*$", re.MULTILINE)
_CAPTURED_RE = re.compile(r"^-+ Captured .*? -+$", re.MULTILINE)


def _full_message(message: str, tb: str) -> str:
    """The exception's first line, whole, from the traceback.

    pytest cuts the message in its summary lines to what is left of 80 columns
    after the test's name, which was nothing for 104 of 115 failures in the dev
    bench tasks (2026-12-24). In a chained traceback the last exception is the
    one the summary names.
    """
    firsts = [block.split("\n", 1)[0][1:].strip() for block in _ERROR_BLOCK_RE.findall(tb)]
    firsts = [f for f in firsts if f]
    return firsts[-1] if firsts else message


def _excerpt(tb: str, limit: int) -> str:
    """A traceback within `limit` characters: the last error first, then the
    frames nearest to it. Captured output is dropped."""
    captured = _CAPTURED_RE.search(tb)
    tb = (tb[:captured.start()] if captured else tb).strip()
    if len(tb) <= limit:
        return tb
    blocks = list(_ERROR_BLOCK_RE.finditer(tb))
    if not blocks:
        return "[...]\n" + tb[-limit:]
    error = tb[blocks[-1].start():]
    if len(error) > limit * 2 // 3:
        error = error[:limit * 2 // 3] + " [...]"
    room = max(limit - len(error), 0)
    frames = tb[:blocks[-1].start()]
    if len(frames) > room:
        # Whole lines only, so no frame is half a path.
        frames = "[...]\n" + frames[len(frames) - room:].partition("\n")[2]
    return frames + error


def describe_failures(failures: List[FailureDetail], max_chars: int = 6000, per_failure: int = 700) -> str:
    """Why each test failed, for a prompt: message plus a bounded traceback.

    Tests that fail with the same message share one traceback, and once
    `max_chars` is spent the rest are counted, not listed.
    """
    lines: List[str] = []
    used = 0
    explained = set()
    for i, fail in enumerate(failures):
        message = fail.message.strip()
        if len(message) > 300:
            message = message[:300] + " [...]"
        entry = f"- {fail.file}::{fail.test_name}: {message}"
        if fail.traceback and fail.message not in explained:
            block = "\n".join("    " + line for line in _excerpt(fail.traceback, per_failure).splitlines())
            if used + len(entry) + len(block) <= max_chars:
                explained.add(fail.message)
                entry += "\n" + block
        if used + len(entry) > max_chars:
            lines.append(f"- ... and {len(failures) - i} more failing test(s)")
            break
        lines.append(entry)
        used += len(entry) + 1
    return "\n".join(lines)


def _parse_pytest_output(output: str) -> dict:
    """Parse pytest output into counts and failure details."""
    result = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "failures": [], "coverage": None}

    summary_line = ""
    for line in reversed(output.splitlines()):
        if re.search(r"\bin\s+\d+(?:\.\d+)?s\b", line):
            summary_line = line
            break

    # Handle case for 'no tests ran'
    if "no tests ran" in summary_line or "no tests ran" in output:
        return result

    if summary_line:
        # Match counts from the terminal summary line only, e.g.
        # "3 passed, 1 failed, 1 error in 0.52s".
        summary_match = re.search(r"(\d+)\s+passed", summary_line)
        if summary_match:
            result["passed"] = int(summary_match.group(1))

        failed_match = re.search(r"(\d+)\s+failed", summary_line)
        if failed_match:
            result["failed"] = int(failed_match.group(1))

        error_match = re.search(r"(\d+)\s+error", summary_line)
        if error_match:
            result["errors"] = int(error_match.group(1))

        skipped_match = re.search(r"(\d+)\s+skipped", summary_line)
        if skipped_match:
            result["skipped"] = int(skipped_match.group(1))

    # Match coverage line like "TOTAL                                          1272    169    87%"
    result["coverage"] = _extract_coverage_from_output(output)

    # Parse FAILED and ERROR summary lines. Collection errors omit the
    # "::test_name" delimiter, e.g. "ERROR tests/test_foo.py - ImportError".
    for match in re.finditer(
        r"^(?:FAILED|ERROR)\s+([\w/._-]+)(?:::([^\n]+?))?(?:\s+-\s+(.*))?$",
        output,
        re.MULTILINE,
    ):
        file_path = match.group(1)
        test_name = match.group(2) or ""
        # Strip "ERROR " prefix from test names (collection errors)
        # This ensures test names match between FAILED and ERROR lines for clustering
        if test_name.startswith("ERROR "):
            test_name = test_name[len("ERROR "):]
        message = match.group(3) or ""

        # Extract traceback for this test
        tb = ""
        if test_name:
            # Handle parametrized tests: pytest traceback headers use dots for :: and 
            # keep brackets for parameters, e.g., "test_func[param]" -> "test_func[param]"
            # Class methods: "TestClass::test_method[param]" -> "TestClass.test_method[param]"
            dot_name = test_name.replace("::", ".")
            # Build header pattern that matches pytest's traceback header format
            # which uses underscores and the test node ID with brackets intact
            escaped_test_name = re.escape(test_name)
            escaped_dot_name = re.escape(dot_name)
            header_pattern = rf"(?:ERROR at (?:setup|teardown)\s+of\s+)?(?:{escaped_test_name}|{escaped_dot_name})"
        else:
            header_pattern = rf"ERROR collecting (?:[^\n]*[/\\])?{re.escape(file_path)}"
        tb_pattern = (
            # One underscore a side is all pytest leaves when the name fills
            # the line, as a parametrized one often does.
            r"^_+\s+" + header_pattern + r"\s+_+$"
            # Section rules start a line; "==" inside one is the failed comparison.
            + r"(.*?)(?=^_+\s+\w.*\s_+$|^={2,}|\Z)"
        )
        tb_match = re.search(tb_pattern, output, re.DOTALL | re.MULTILINE)
        if tb_match:
            tb = tb_match.group(1).strip()

        if not message and not test_name and tb:
            error_lines = [
                line.strip()
                for line in re.findall(r"^E\s+(.+)$", tb, re.MULTILINE)
                if line.strip()
            ]
            if error_lines:
                message = error_lines[-1]
        if not message.strip() or message.rstrip().endswith("..."):
            message = _full_message(message, tb)

        # Try to extract line number from traceback sections using robust parser
        line_num = None
        search_target = tb if tb else output
        
        # First try the simple file:line pattern
        line_match = re.search(rf"{re.escape(file_path)}:(\d+)", search_target)
        if line_match:
            line_num = int(line_match.group(1))
        else:
            # Fall back to comprehensive location parsing from traceback/message
            parsed_file, parsed_line = _parse_location_from_string(search_target, "traceback")
            if parsed_line is not None:
                line_num = parsed_line
                if parsed_file:
                    file_path = parsed_file

        result["failures"].append(
            FailureDetail(
                test_name=test_name,
                file=file_path,
                line=line_num,
                message=message,
                traceback=tb,
            )
        )

    return result

def _extract_coverage_from_output(output: str) -> Optional[float]:
    """Extract coverage percent from pytest output using the TOTAL line.
    Supports both integer and decimal percentages (e.g., 80.5%)."""
    # Allow optional leading whitespace for robustness.
    match = _COVERAGE_PATTERN.search(output)
    return float(match.group(1)) if match else None

def _run_tests_sandboxed(repo_root: Path, config: SafetyConfig, timeout: int, phase: Optional[str] = None) -> RunnerOutcome:
    """Run tests inside a Docker container."""
    log.info("Running tests in sandbox in phase: %s", phase or "unknown")
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{repo_root}:/app",
        "-w", "/app",
        config.sandbox_image,
        "bash", "-c", "pip install -e .[test] > /dev/null && pytest --tb=short -q --cov=ouroboros"
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        combined_output = proc.stdout + "\n" + proc.stderr
        parsed = _parse_pytest_output(combined_output)
        return RunnerOutcome(
            passed=parsed["passed"],
            failed=parsed["failed"],
            errors=parsed["errors"],
            skipped=parsed["skipped"],
            failure_details=parsed["failures"],
            stdout=combined_output,
            returncode=proc.returncode,
            coverage_percent=parsed.get("coverage"),
        )
    except Exception as e:
        log.error("Sandbox execution failed: %s (phase: %s)", e, phase or "unknown")
        return RunnerOutcome(stdout=f"Sandbox error: {e}", returncode=-1)


# pytest-xdist workers. The Pi has 4 cores; its suite took ~110 s serially
# (2026-12-21), and a third of that on 4 workers locally.
_MAX_TEST_WORKERS = 4


def _has_xdist() -> bool:
    return importlib.util.find_spec("xdist") is not None


def _test_workers() -> int:
    """How many xdist workers to use, or 0 to run serially."""
    if not _has_xdist():
        return 0
    cores = os.cpu_count() or 1
    return min(_MAX_TEST_WORKERS, cores) if cores > 1 else 0


def _pytest_args(repo_root: Path, with_cov: bool, parallel: bool) -> List[str]:
    args = ["--tb=short", "-q"]
    workers = _test_workers() if parallel else 0
    if workers:
        args += ["-n", str(workers)]
    if with_cov:
        # By path, not by package name. With --cov=ouroboros, coverage.py
        # decides per file, the first time the file runs, from the running
        # module's name; a test that imports src.ouroboros.x leaves x unmeasured
        # for the rest of that process. Serially the test order hid it; on 4
        # workers coverage read 78% instead of 81%, past the 1-point gate.
        source = "src/ouroboros" if (repo_root / "src" / "ouroboros").is_dir() else "ouroboros"
        args.append(f"--cov={source}")
    return args


def _run_pytest(
    repo_root: Path, timeout: int, with_cov: bool, phase: Optional[str] = None, parallel: bool = True,
) -> RunnerOutcome:
    log.info("Running tests directly in phase: %s (with_cov=%s)", phase or "unknown", with_cov)
    cmd = [sys.executable, "-m", "pytest", *_pytest_args(repo_root, with_cov, parallel)]
    try:
        proc = subprocess.run(
            cmd, cwd=repo_root, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        log.error("Tests timed out in phase: %s (with_cov=%s)", phase or "unknown", with_cov)
        return RunnerOutcome(stdout="Tests timed out", returncode=-1)
    except FileNotFoundError:
        log.error("pytest not found in phase: %s (with_cov=%s)", phase or "unknown", with_cov)
        return RunnerOutcome(stdout="pytest not found", returncode=-1)

    combined_output = proc.stdout + "\n" + proc.stderr
    parsed = _parse_pytest_output(combined_output)
    return RunnerOutcome(
        passed=parsed["passed"],
        failed=parsed["failed"],
        errors=parsed["errors"],
        skipped=parsed["skipped"],
        failure_details=parsed["failures"],
        stdout=combined_output,
        returncode=proc.returncode,
        coverage_percent=parsed.get("coverage"),
    )


# A green full-suite result, kept per tree. Each cycle starts by running the
# suite on main, which most cycles have not changed: on the Pi that is ~110s of
# a ~17 minute cycle, repeated every 15 minutes (2026-12-21). Only green runs
# are kept, so a flaky failure is never replayed, and only for a day.
_RESULT_CACHE_DIR = Path.home() / ".cache" / "ouroboros" / "test-runs"
_RESULT_CACHE_SECONDS = 24 * 3600


def _git(repo_root: Path, *args: str) -> Optional[str]:
    try:
        proc = subprocess.run(["git", *args], cwd=repo_root, capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _tree_key(repo_root: Path) -> Optional[str]:
    """A key for exactly the code the suite would run, or None.

    None unless every file but the auto-committed state files matches HEAD:
    those change every cycle, so keying on HEAD would never hit. Untracked
    files count as changes, since a new test file changes what runs.
    """
    from .git_ops import _is_auto_state_path

    status = _git(repo_root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    tree = _git(repo_root, "ls-tree", "-r", "HEAD")
    if status is None or tree is None:
        return None
    for entry in filter(None, status.split("\0")):
        path = entry[3:] if len(entry) > 3 and entry[2] == " " else entry
        if not _is_auto_state_path(path):
            return None
    kept = [line for line in tree.splitlines() if not _is_auto_state_path(line.split("\t", 1)[-1])]
    digest = hashlib.sha256("\n".join(kept).encode())
    digest.update(f"{sys.executable}|{sys.version}".encode())
    # Coverage differs by how it is measured, so a result from another setup
    # would trip the coverage gate against this one.
    digest.update(" ".join(_pytest_args(repo_root, with_cov=True, parallel=True)).encode())
    return digest.hexdigest()


def _cached_outcome(key: str) -> Optional[RunnerOutcome]:
    path = _RESULT_CACHE_DIR / f"{key}.json"
    try:
        if time.time() - path.stat().st_mtime > _RESULT_CACHE_SECONDS:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        data["failure_details"] = []
        return RunnerOutcome(**data)
    except (OSError, ValueError, TypeError):
        return None


def _store_outcome(key: str, outcome: RunnerOutcome) -> None:
    if not outcome.success:
        return
    try:
        _RESULT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        data = asdict(outcome)
        data["stdout"] = data["stdout"][-20000:]
        (_RESULT_CACHE_DIR / f"{key}.json").write_text(json.dumps(data), encoding="utf-8")
    except (OSError, TypeError, ValueError) as e:
        log.debug("Could not cache the test result: %s", e)


def _run_target_tests(target: crew.Target, timeout: int) -> RunnerOutcome:
    """Another repository's suite, always sandboxed: its tests are not our code."""
    from .nightcrew.sandbox import SandboxError, run_target_tests

    try:
        ran = run_target_tests(target, timeout=max(timeout, int(target.suite_seconds * 3)))
    except SandboxError as exc:
        log.error("Cannot run the tests of %s: %s", target.name, exc)
        return RunnerOutcome(stdout=f"Sandbox error: {exc}", returncode=-1)
    counts = ran.counts()
    return RunnerOutcome(
        passed=counts["passed"], failed=counts["failed"], errors=counts["error"], skipped=counts["skipped"],
        failure_details=_parse_pytest_output(ran.output)["failures"], stdout=ran.output, returncode=ran.returncode,
    )


def run_tests(repo_root: Path, timeout: int = 120, phase: Optional[str] = None) -> RunnerOutcome:
    """Run pytest with coverage in the repo and return structured results.

    Args:
        repo_root: Root directory of the repository to test.
        timeout: Maximum number of seconds to allow the test run to complete.
        phase: Optional identifier for the current fix attempt stage (e.g., "plan",
            "generate", "validate", "apply", or "unknown" if not provided). This
            aids in tracking which stage a test run belongs to.
    """
    import json

    config = SafetyConfig()
    phase = phase or "unknown"
    log.info("Running tests in phase: %s", phase)

    target = crew.for_repo(repo_root)
    if target is not None:
        return _run_target_tests(target, timeout)

    if config.sandbox_enabled:
        return _run_tests_sandboxed(repo_root, config, timeout, phase)

    key = _tree_key(repo_root)
    cached = _cached_outcome(key) if key else None
    if cached is not None:
        log.info("Tests: this tree passed earlier; reusing that result (%s)", cached.summary())
        return cached

    outcome = _run_pytest(repo_root, timeout, with_cov=True, phase=phase)

    # If the coverage plugin is missing, pytest aborts with a usage error
    # (returncode 4, zero tests collected). That previously made the validation
    # gate silently hollow -- it saw "0 passed" before and after a change and
    # declared "no regression". Retry without --cov so a missing plugin can
    # never disable the safety net again.
    if outcome.returncode == 4 or (
        outcome.total == 0 and "unrecognized arguments" in outcome.stdout
    ):
        log.warning("pytest usage error (pytest-cov or xdist missing?); retrying serially without coverage")
        outcome = _run_pytest(repo_root, timeout, with_cov=False, phase=phase, parallel=False)

    if key:
        _store_outcome(key, outcome)

    if outcome.failure_details:
        log.info("Fix attempt failure signals in phase %s:", phase)
        log.info("Phase %s: %d failures encountered", phase, len(outcome.failure_details))
        for failure in outcome.failure_details:
            truncated_traceback = failure.traceback[:200] + "..." if len(failure.traceback) > 200 else failure.traceback
            data = {
                "test_name": failure.test_name,
                "file": failure.file,
                "line": failure.line,
                "message": failure.message,
                "traceback": truncated_traceback
            }
            log.info("  %s", json.dumps(data))

    return outcome
