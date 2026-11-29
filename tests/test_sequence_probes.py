from harness.probes import tool_applies, tool_cases


def test_recombine_mixed_width_public_operations_and_preserve_data_header():
    statement = "В первой строке дано N и количество операций; операции меняют массив."
    sample = b"5 2\n7 8 9 10 11\n1 1 5 4\n2 2 5\n"
    cases = dict(
        tool_cases(None, "operation_sequences", samples=[sample], statement=statement)
    )
    assert tool_applies("operation_sequences", None, statement)
    assert cases["adjacent_operation_reversal"] == b"5 2\n7 8 9 10 11\n2 2 5\n1 1 5 4\n"
    assert (
        cases["repeated_adjacent_operation"]
        == b"5 3\n7 8 9 10 11\n1 1 5 4\n1 1 5 4\n2 2 5\n"
    )
    assert cases["alternating_operation_block"].startswith(b"5 4\n7 8 9 10 11\n")


def test_version_dependent_operations_only_append_explicit_read():
    statement = "Дано количество операций над персистентными версиями."
    cases = list(
        tool_cases(
            None,
            "operation_sequences",
            samples=[b"2\nrollback 0\nget 1\n"],
            statement=statement,
        )
    )
    assert cases == [("repeated_final_read", b"3\nrollback 0\nget 1\nget 1\n")]


def test_sequence_recombination_does_not_guess_count_from_unrelated_statement():
    assert not list(
        tool_cases(
            None,
            "operation_sequences",
            samples=[b"3\n1 1\n2 1\n2 2\n"],
            statement="Измените массив.",
            max_bytes=1024,
        )
    )


def test_untyped_array_header_disambiguates_two_possible_counts():
    statement = "Дан массив и количество операций обновления."
    sample = b"3 2\n7 8 9\n1 1 3\n2 1\n"
    cases = dict(
        tool_cases(None, "operation_sequences", samples=[sample], statement=statement)
    )
    assert cases["adjacent_operation_reversal"] == b"3 2\n7 8 9\n2 1\n1 1 3\n"
