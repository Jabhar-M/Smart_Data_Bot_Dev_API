"""
Smart Data Bot Test Runner

This script runs tests for the Smart Data Bot application.
"""

import sys
import subprocess
import argparse
import warnings
from pathlib import Path

# Filter out the specific deprecation warnings we're seeing
warnings.filterwarnings("ignore", category=DeprecationWarning, 
                      message="builtin type SwigPyPacked has no __module__ attribute")
warnings.filterwarnings("ignore", category=DeprecationWarning, 
                      message="builtin type SwigPyObject has no __module__ attribute")
warnings.filterwarnings("ignore", category=DeprecationWarning, 
                      message="builtin type swigvarlink has no __module__ attribute")

PYTHON_EXEC = str(Path(__file__).parent / ".venv" / "Scripts" / "python.exe")

def run_tests(test_type=None, test_file=None, exclude_advanced=False):
    """Run tests based on the specified type and/or file."""
    # Use a simpler approach with pytest's -p no:warnings flag to disable all warnings
    cmd = [PYTHON_EXEC, "-m", "pytest", "-p", "no:warnings"]
    
    # Specific tests that are known to work reliably
    stable_unit_tests = [
        "tests/unit_tests/unit_test.py::test_chat_agent_internal_data_tool",
        "tests/unit_tests/unit_test.py::test_chat_agent_web_search_tool",
        "tests/unit_tests/unit_test.py::test_insert_prompt_data",
        "tests/unit_tests/unit_test.py::test_insert_user_success",
        "tests/unit_tests/unit_test.py::test_submit_and_process_files", 
        "tests/unit_tests/unit_test.py::test_chat_email_authorization"
    ]
    
    if test_file:
        # Run a specific test file
        cmd.extend([test_file, "-v"])
    elif test_type == "unit":
        if exclude_advanced:
            # Only run stable unit tests
            cmd.extend(stable_unit_tests + ["-v"])
        else:
            cmd.extend(["tests/unit_tests/", "-v"])
    elif test_type == "stable":
        # Run only the stable tests
        cmd.extend(stable_unit_tests + ["-v"])
    elif test_type == "integration":
        cmd.extend(["tests/integration_tests/", "-v"])
    elif test_type == "security":
        cmd.extend(["tests/security_tests/", "-v"])
    elif test_type == "workflows":
        cmd.extend(["tests/integration_tests/test_workflows.py", "-v"])
    elif test_type == "enhanced_security":
        cmd.extend(["tests/security_tests/test_enhanced_security.py", "-v"])
    else:
        # Run all tests, but if exclude_advanced is true, run only stable ones
        if exclude_advanced:
            cmd.extend(stable_unit_tests + ["tests/integration_tests/", "tests/security_tests/", "-v"])
        else:
            cmd.extend(["tests/"])
    
    # Exclude problematic tests that require complex LangChain mocking
    if exclude_advanced and test_type not in ["stable", "integration", "security", "workflows", "enhanced_security"]:
        # Build a list of test functions to skip
        skip_tests = [
            "test_sql_generator_agent",
            "test_visualization_agent",
            "test_python_shell_execution",
            "test_execute_sql_query_tool",
            "test_sql_generator_agent_error_handling",
            "test_database_connection_error_handling"
        ]
        
        # Build the skip expression - use double quotes for the command line
        skip_expr = " and ".join([f"not {name}" for name in skip_tests])
        cmd.append(f"-k \"{skip_expr}\"")
    
    print(f"Running command: {' '.join(cmd)}")
    result = subprocess.run(cmd)
    return result.returncode

def run_multiple_tests(test_types, test_file=None, exclude_advanced=False):
    """Run multiple test types in sequence."""
    for test_type in test_types:
        print(f"\n--- Running {test_type} tests ---\n")
        exit_code = run_tests(test_type, test_file, exclude_advanced)
        if exit_code != 0:
            return exit_code
    return 0

def main():
    """Parse command line arguments and run tests."""
    parser = argparse.ArgumentParser(description="Run tests for the Smart Data Bot application")
    parser.add_argument("test_types", nargs="*", 
                     choices=["unit", "integration", "security", "all", 
                              "workflows", "enhanced_security", "stable"],
                     help="Type(s) of tests to run (default: all)")
    parser.add_argument("--file", "-f", dest="test_file",
                     help="Specific test file to run (overrides test_type)")
    parser.add_argument("--basic", "-b", action="store_true",
                     help="Skip tests that require complex external dependencies")
    
    args = parser.parse_args()
    
    # Default to 'all' if no test types specified
    test_types = args.test_types if args.test_types else ["all"]
    
    if len(test_types) == 1:
        # Single test type
        test_type = None if test_types[0] == "all" else test_types[0]
        exit_code = run_tests(test_type, args.test_file, args.basic)
    else:
        # Multiple test types
        exit_code = run_multiple_tests(test_types, args.test_file, args.basic)
    
    sys.exit(exit_code)

if __name__ == "__main__":
    main()
