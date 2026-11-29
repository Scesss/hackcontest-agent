import json

from harness.sandbox import CPP_COMPILE, Program


def test_python_judge_runtime_and_explicit_digit_limit(tmp_path):
    source = tmp_path / "candidate.py"
    source.write_text(
        "import json, os, sys\n"
        "value = input()\n"
        "print(json.dumps([sys.executable, sys.argv, list(sys.version_info[:3]), "
        "sys.flags.dont_write_bytecode, sys.get_int_max_str_digits(), "
        "os.getenv('PYTHONINTMAXSTRDIGITS'), os.getenv('LANG'), len(str(int(value)))]))\n"
    )
    cache = tmp_path / "cache"
    value = b"9" * 5000 + b"\n"
    program = Program(source, cache)
    result = program.run(value, 2)
    assert result.status == "ok"
    assert json.loads(result.output) == [
        "/usr/bin/python3",
        ["solution.py"],
        [3, 12, 3],
        1,
        0,
        "0",
        "C.UTF-8",
        5000,
    ]
    assert program.run(value, 2, python_digit_limit=4300).status == "runtime_error"
    assert Program(source, cache, unlimited_python=False).run(value, 2).status == (
        "runtime_error"
    )


def test_cpp_judge_flags_and_dialect(tmp_path):
    source = tmp_path / "candidate.cpp"
    source.write_text(
        "#include <iostream>\n"
        "#ifndef __OPTIMIZE__\n"
        "#error The judge compiler must optimize.\n"
        "#endif\n"
        "int main(int argc, char**) { std::cout << __cplusplus << ' ' << argc << '\\n'; }\n"
    )
    assert CPP_COMPILE == (
        "g++",
        "-std=c++17",
        "-O2",
        "-pipe",
        "-fmax-errors=3",
        "solution.cpp",
        "-o",
        "program",
    )
    cache = tmp_path / "cache"
    first = Program(source, cache)
    result = first.run(b"", 2)
    assert result.status == "ok"
    assert result.output == "201703 1\n"
    assert Program(source, cache).path == first.path
