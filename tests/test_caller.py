import codecs

import pytest

from refbound.caller import MAX_CALLER_BYTES, CallSite, scan_calls
from refbound.inputs import InputError


def scan(code: str) -> tuple[CallSite, ...]:
    return scan_calls(code.encode(), "httpx")


def test_direct_aliases_and_source_coordinates() -> None:
    code = """import httpx as h
from httpx import AsyncClient as A
from other import Client
memo = "π"; h.Client(proxies="private", timeout=1)
A()
Client()
"""
    calls = scan(code)
    assert calls == (
        CallSite("httpx.Client", 4, 14, 0, ("proxies", "timeout"), None),
        CallSite("httpx.AsyncClient", 5, 1, 0, (), None),
    )
    assert "private" not in repr(calls)
    assert scan_calls(codecs.BOM_UTF8 + b"import httpx; httpx.Client()", "httpx")[0].column == 18


def test_nested_scope_shadows_do_not_poison_unrelated_calls() -> None:
    code = """import httpx as h
def shadowed(h):
    return h.Client(proxies=1)
def clean():
    return h.Client(proxies=2)
[h.Client() for h in items]
(lambda h: h.Client())(fake)
h.Client()
"""
    calls = scan(code)
    assert [c.uncertainty for c in calls] == [
        "shadowed-binding",
        None,
        "shadowed-binding",
        "shadowed-binding",
        None,
    ]


@pytest.mark.parametrize(
    "binding",
    [
        "h = surrogate",
        "del h",
        "for h in items: pass",
        "try: pass\nexcept Error as h: pass",
        "match value:\n    case {'key': h}: pass",
        "with ctx as h: pass",
        "def h(): pass",
        "from other import Client as h",
        "def mutate():\n    global h\n    h = value",
        "any((h := item) for item in names)",
    ],
)
def test_binding_ambiguity_is_visible(binding: str) -> None:
    result = scan(f"import httpx as h\n{binding}\nh.Client()")
    assert len(result) == 1 and result[0].uncertainty == "shadowed-binding"


@pytest.mark.parametrize(
    "code,reason",
    [
        ("if condition:\n    import httpx as h\nh.Client()", "unconfirmed-import"),
        ("h.Client()\nimport httpx as h", "unconfirmed-import"),
        ("import httpx as h\nimport httpx as h\nh.Client()", "unconfirmed-import"),
        ("import httpx as h\nfrom extra import *\nh.Client()", "dynamic-namespace"),
        ("import httpx as h\nh.Client = replacement\nh.Client()", "dynamic-namespace"),
        (
            "import httpx as h\nimport httpx as other\nsetattr(other,'Client',f)\nh.Client()",
            "dynamic-namespace",
        ),
        ("import httpx as h\nexec(text)\nh.Client()", "dynamic-namespace"),
        ("from httpx import post as send\nsend(*args)", "unpacked-arguments"),
        ("from httpx import post as send\nsend(**kwargs)", "unpacked-arguments"),
    ],
)
def test_uncertain_call_forms(code: str, reason: str) -> None:
    calls = scan(code)
    assert len(calls) == 1 and calls[0].uncertainty == reason


def test_submodules_namespace_and_indirect_receivers() -> None:
    code = """import foo.bar
from foo.bar.core import op as do
import foo.bar as fb
foo.bar.A(1, 2)
foo.other.B()
do(one=y)
fb.b(2)
fb.Client().get(url)
thing()
"""
    calls = scan_calls(code.encode(), "foo.bar")
    assert [(c.symbol, c.positional, c.uncertainty) for c in calls] == [
        ("foo.bar.A", 2, None),
        ("foo.bar.core.op", 0, None),
        ("foo.bar.b", 1, None),
        ("foo.bar.Client", 0, None),
        ("foo.bar.Client.get", 1, None),
    ]
    assert calls[-1].receiver == "foo.bar.Client"
    assert scan("import httpxc\nhttpxc.Client()") == ()


def test_two_possible_api_symbols_are_never_resolved_arbitrarily() -> None:
    calls = scan("from httpx import post as send\nfrom httpx import put as send\nsend()")
    assert calls[0].uncertainty == "ambiguous-import" and calls[0].symbol == "httpx"


@pytest.mark.parametrize(
    "raw",
    [
        b"import httpx\n(",
        b"a\x00b",
        bytes([0xFF]),
        b"# coding: latin1\nimport httpx",
        b"x" * (MAX_CALLER_BYTES + 1),
        b"import httpx\n" + b"httpx.f()\n" * 1025,
        b"x=" + b"~" * 81 + b"x",
        b"import httpx\nhttpx.f(" + b"1," * 257 + b")",
    ],
)
def test_malformed_and_bounded_inputs(raw: bytes) -> None:
    with pytest.raises(InputError):
        scan_calls(raw, "httpx")


def test_writes_through_simple_module_alias_or_namespace_dictionary() -> None:
    cases = [
        "a = h\nb = a\nb.Client = replacement",
        "h.__dict__.update(updates)",
    ]
    for write in cases:
        result = scan(f"import httpx as h\n{write}\nh.Client()")
        assert result[-1].uncertainty == "dynamic-namespace"


@pytest.mark.parametrize(
    "code",
    [
        "return\nimport httpx\nhttpx.Client()",
        "import httpx\nhttpx.Client(proxies=1,proxies=2)",
        "def bad():\n    nonlocal missing\nimport httpx\nhttpx.Client()",
        "break\nimport httpx\nhttpx.Client()",
    ],
)
def test_reject_compile_only_scope_errors(code: str) -> None:
    with pytest.raises(InputError, match="invalid Python 3.12 caller source"):
        scan(code)


def test_class_context_private_names_cannot_prove_a_binding() -> None:
    code = """import httpx as __client
import httpx as h
class Example:
    a = __client.Client()
    def run(self):
        return h.__client.connect()
    def nested(self):
        return [__client.Client() for _ in []]
    b = h.__call__()
__client.Client()
h.__client.connect()
"""
    assert [call.uncertainty for call in scan(code)] == [
        "class-private-name",
        "class-private-name",
        "class-private-name",
        None,
        None,
        None,
    ]
