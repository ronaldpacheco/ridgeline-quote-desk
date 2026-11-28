from ridgeline_quote_desk.schemas import LineResult, RFQContext
from ridgeline_quote_desk.stages import search


def line(pn=None, desc=None, n=1, unit="EA", qty=1):
    return LineResult(line=n, as_written=pn or desc or "x", quantity=qty, unit=unit, part_number=pn, description=desc)


def test_csv_lookups(services):
    data = services.data
    assert len(data.products()) == 200
    assert data.get_product(" rl171482 ").part_number == "RL171482"
    assert [x.ridgeline_part_number for x in data.cross_references("APX-VB-B55")] == ["RL125203"]
    assert data.cross_references("apxvbb55")  # punctuation-insensitive fallback
    # Ridgeline column is searched too
    assert {x.competitor_part_number for x in data.cross_references("RL125203")} == {"APX-VB-B55", "NF-266931"}


def test_find_customer_by_name_and_domain(services):
    c, score = services.data.find_customer("Kowalski Machine", None)
    assert c.customer_id == "C1004" and score >= 85
    c, score = services.data.find_customer(None, "dispatch@granitepeakmining.example")
    assert c.customer_id == "C1008" and score >= 85
    c, score = services.data.find_customer("Acme Rockets", None)
    assert score < 85


def test_exact_ridgeline_part_number(services):
    ln = line("RL159429", unit="EA", qty=3)
    assert search.resolve_part_number(ln, services)
    assert (ln.ridgeline_part_number, ln.match_method, ln.confidence) == ("RL159429", "ridgeline_part_number", 1.0)
    assert any("per BX" in n for n in ln.notes)  # customer unit vs sell unit noted


def test_competitor_cross_reference(services):
    ln = line("APX-BB-6206ZZ")
    search.resolve_part_number(ln, services)
    assert (ln.ridgeline_part_number, ln.match_method) == ("RL178907", "cross_reference")
    assert not ln.needs_review


def test_discontinued_part_follows_replacement(services):
    ln = line("APX-HF-JIC08-90")
    search.resolve_part_number(ln, services)
    assert ln.ridgeline_part_number == "RL120374"
    assert "discontinued_replaced" in ln.flags and "RL150432" in " ".join(ln.notes)


def test_xref_notes_lower_confidence(services):
    ln = line("NF-735656")  # "pkg qty differs"
    search.resolve_part_number(ln, services)
    assert ln.ridgeline_part_number == "RL136048"
    # caveat kept in the note for pre_review to verify; no automatic review
    assert "pkg qty differs" in " ".join(ln.notes) and not ln.needs_review and ln.confidence < 0.95


def test_duplicate_cross_reference_is_ambiguous(services):
    ln = line("NF-610338")
    assert search.resolve_part_number(ln, services)
    assert ln.ridgeline_part_number is None and "ambiguous_cross_reference" in ln.flags
    assert {c.part_number for c in ln.candidates} == {"RL177128", "RL107716"}


def test_unknown_part_number_falls_back_to_rag(services):
    ln = line("APX-FL-HE10", desc="hydraulic return element 10 micron cellulose")
    assert search.resolve_part_number(ln, services) is False
    assert not ln.matched and not ln.needs_review


def test_search_stage_skips_lines_without_part_numbers(services):
    ctx = RFQContext(rfq_id="r", lines=[line(desc="6204-2RS bearings", n=1), line("APX-VB-B55", n=2)])
    search.run(ctx, services)
    assert not ctx.lines[0].matched and ctx.lines[1].ridgeline_part_number == "RL125203"


def test_unverified_xref_note_goes_to_review(services):
    ln = line("NF-266931")  # maps to RL125203, no note -> clean
    search.resolve_part_number(ln, services)
    assert not ln.needs_review
    from ridgeline_quote_desk.schemas import CrossReference

    services.data._xref_index["NF-TEST"] = [CrossReference(competitor="N", competitor_part_number="NF-TEST",
                                                          ridgeline_part_number="RL125203", notes="dup? confirm")]
    ln = line("NF-TEST")
    search.resolve_part_number(ln, services)
    assert "xref_unverified" in ln.flags and ln.needs_review and ln.confidence == 0.6


def test_output_unit_only_converts_after_pre_review(services):
    from ridgeline_quote_desk.stages.hold_review import _output_unit

    ln = line("RL165435", unit="EA", qty=300)  # sold per BX
    search.resolve_part_number(ln, services)
    assert _output_unit(ln) == "EA"  # unconfirmed conversion: keep customer unit
    ln.pre_review = "pass"
    assert _output_unit(ln) == "BX"
