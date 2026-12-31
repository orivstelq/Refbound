from refbound.requirements import requirements


def test_compound_condition_and_negation() -> None:
    parts = requirements("If a key is missing, what error occurs and how can I avoid it?")
    assert [p.kind for p in parts] == ["exception", "procedure"]
    assert all(p.search.startswith("If a key is missing, ") for p in parts)
    assert requirements("Can I use it without copying?")[0].negated


def test_boundaries() -> None:
    for q in ("Compare bytes and strings", "Use `foo and bar`?", "Read x and y?"):
        assert len(requirements(q)) == 1
    assert len(requirements("A? B? C? D?")) == 1
