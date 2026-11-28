from types import SimpleNamespace

import pytest

from harness.guidance import proposal
from harness.modular import (
    MODULO_REVIEW,
    modulo_sites,
    modulus_definitions,
    probe_input,
)


def test_modulo_source_sites():
    py = 'M = 10**9+7\n# x %= bogus\ns = "%d" % n\nv = (a+b)%M\nv %= 10\nw=pow(a,b,mod=M)\nq,r = divmod(x,M)\n'
    assert modulo_sites(py, ".py") == [(4, "M"), (5, "10"), (6, "M"), (7, "M")]
    assert modulus_definitions(py, modulo_sites(py, ".py")) == [(1, "M = 10**9+7")]
    cpp = 'int f(int n) {\n  const int M = 11;\n  // a %= 7\n  printf("%d", n);\n  n %= M;\n  return (n+1)%3;\n}'
    assert modulo_sites(cpp, ".cpp") == [(5, "M"), (6, "3")]
    assert modulus_definitions(cpp, modulo_sites(cpp, ".cpp")) == [
        (2, "const int M = 11;")
    ]


def test_congruence_preserves_all_moduli():
    p = {"base": 13, "moduli": [6, 9, 6], "k": 2}
    assert probe_input("2\n{base}\n{shifted}\n", p) == b"2\n13\n49\n"
    assert probe_input("{shifted}", dict(p, k=-1)) == b"-5"
    long_value = "1" + "0" * 4999
    assert (
        probe_input("{shifted}", {"base": long_value, "moduli": [2], "k": 1})
        == (long_value[:-1] + "2").encode()
    )
    for params in (
        dict(p, k=0),
        dict(p, moduli=[]),
        dict(p, moduli=[-3]),
        dict(p, base=True),
    ):
        with pytest.raises(ValueError):
            probe_input("{shifted}", params)


@pytest.mark.parametrize("action", ["direct", "hypothesis"])
def test_contest_proposal_materializes_the_models_recipe(tmp_path, action):
    f = tmp_path / "candidate.py"
    f.write_text("M = 7\nx = int(input())\nprint(x%M==1)\n")
    task = SimpleNamespace(
        id="1",
        paths={"2": f},
        statement="Is the number one?",
        reference_path=f,
        grammar=None,
        history={"2": []},
        hypotheses={"2": set()},
    )
    recipe = {"base": 1, "k": 2, "moduli": [7]}

    class Model:
        def supports_block_reviews(self, pair):
            return False

        def ask(self, act, pair, payload):
            assert payload["remainder_sites"] == [(3, "M")]
            assert MODULO_REVIEW in payload["modular_review"]
            if act == "direct":
                return {"input": "{shifted}\n", "congruence": recipe}
            return {
                "line": 3,
                "hypothesis": "uses residue equality",
                "prediction": "false positive",
                "params": {"input_text": "{shifted}\n", "congruence": recipe},
            }

    data, _ = proposal(task, "2", Model(), action, lambda *a, **k: None)
    assert data == b"15\n"
