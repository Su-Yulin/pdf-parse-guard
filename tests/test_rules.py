"""Positive and negative regression tests for QA invariant rules."""
from __future__ import annotations

from pdf_parse_guard.config import GuardProfile
from pdf_parse_guard.rules import PageContext, build_default_registry, compute_composite_grade


def _eval(ctx: PageContext, engine: str = "generic", profile: GuardProfile | None = None) -> list:
    return build_default_registry().evaluate(ctx, engine=engine, profile=profile)


def _ids(findings: list, severity: str | None = None) -> set[str]:
    return {f.rule_id for f in findings if severity is None or f.severity == severity}


def test_registry_has_unique_rule_ids_and_disable_works() -> None:
    reg = build_default_registry()
    ids = [r.rule_id for r in reg.list_rules()]
    assert len(ids) == len(set(ids))
    assert len(ids) >= 25

    ctx = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="Bad \ufffd char")
    assert "replacement" in _ids(_eval(ctx))
    assert "replacement" not in _ids(reg.evaluate(ctx, engine="generic", disabled={"replacement"}))


def test_replacement_detects_pua_and_fffd_but_passes_clean_text() -> None:
    bad = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="Matrix \ue001 and \ufffd here")
    assert "replacement" in _ids(_eval(bad), "warn")

    good = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="Clean English text with $x^2 + y^2 = 1$.")
    assert "replacement" not in _ids(_eval(good))


def test_formula_swallows_prose_positive_and_negative() -> None:
    bad_intertext = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="$$a = b \\intertext{and then we get} c = d$$")
    assert "formula_swallows_prose" in _ids(_eval(bad_intertext), "warn")

    bad_overlap = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md="The variance of the estimator equals zero.\n\n$$x = \\text{variance of the estimator}$$\n",
    )
    assert "formula_swallows_prose" in _ids(_eval(bad_overlap), "warn")

    good = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="Consider the integral:\n\n$$\\int_0^1 x^2 \\, dx = \\frac{1}{3}$$\n")
    assert "formula_swallows_prose" not in _ids(_eval(good))


def test_runaway_loop_detected() -> None:
    bad = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="$$" + ("\\\\ " * 25) + "$$")
    assert "runaway" in _ids(_eval(bad), "warn")


def test_math_split_mineru_distinguishes_tagged_continuation() -> None:
    md = "$$\n= x + 1\n$$\n\n$$\na = 1 \\tag{4.29a}\n$$\n\n$$\n+ b \\tag{4.29b}\n$$"
    ctx = PageContext(engine="mineru", pdf_text="ok", parsed_text=md, parsed_md=md)
    findings = _eval(ctx, engine="mineru")
    assert "math_split_mineru" in _ids(findings, "warn")
    assert "math_split_mineru" in _ids(findings, "info")


def test_html_table_rowspan_overflow_and_valid_span() -> None:
    bad_html = "<table><tr><td rowspan='465'>x</td><td></td></tr><tr><td></td></tr></table>"
    bad = PageContext(pdf_text="ok", parsed_text="ok", parsed_md=bad_html)
    assert "html_table_shape" in _ids(_eval(bad), "warn")

    good_html = "<table><tr><th rowspan='2'>ID</th><th colspan='2'>Value</th></tr><tr><th>Min</th><th>Max</th></tr><tr><td>1</td><td>2</td><td>3</td></tr></table>"
    good = PageContext(pdf_text="ok", parsed_text="ok", parsed_md=good_html)
    assert "html_table_shape" not in _ids(_eval(good))


def test_markdown_single_column_prose_table_detected() -> None:
    long_line = "This is a long dictionary definition paragraph collapsed into one column."
    md = f"| {long_line} |\n| --- |\n| {long_line} |\n| {long_line} |"
    ctx = PageContext(pdf_text="ok", parsed_text=md, parsed_md=md)
    assert "single_col_table" in _ids(_eval(ctx), "warn")


def test_umlaut_gap_does_not_flag_single_letter_math_var() -> None:
    ok_md = "Wir integrieren $f$ über das Intervall [0, 1] und schreiben f über A."
    ctx = PageContext(lang_profile="de", pdf_text="ok", parsed_text=ok_md, parsed_md=ok_md)
    assert "umlaut_gap" not in _ids(_eval(ctx))


def test_umlaut_gap_structural_and_pdf_ground_truth() -> None:
    # Negative: normal German phrases never trigger even without word whitelists
    normal_md = "Druck ändert sich; sind ähnlich; 16 kW übertragen; zu überprüfen; vom übertragenen."
    ctx_pdf = PageContext(
        lang_profile="de",
        has_pdf=True,
        pdf_text=normal_md,
        parsed_text=normal_md,
        parsed_md=normal_md,
    )
    assert "umlaut_gap" not in _ids(_eval(ctx_pdf))

    ctx_no_pdf = PageContext(
        lang_profile="de",
        has_pdf=False,
        pdf_text="",
        parsed_text=normal_md,
        parsed_md=normal_md,
    )
    assert "umlaut_gap" not in _ids(_eval(ctx_no_pdf))

    # Positive 1: split word verified against unspaced original PDF text
    broken_md = "Die Kr äfte wirken auf den Balken."
    ctx_verified = PageContext(
        lang_profile="de",
        has_pdf=True,
        pdf_text="Die Kräfte wirken auf den Balken.",
        parsed_text=broken_md,
        parsed_md=broken_md,
    )
    assert "umlaut_gap" in _ids(_eval(ctx_verified), "warn")

    # Positive 2: isolated single umlaut character caught even without PDF
    iso_md = "Die Kr ä fte wirken auf den Balken."
    ctx_iso = PageContext(
        lang_profile="de",
        has_pdf=False,
        pdf_text="",
        parsed_text=iso_md,
        parsed_md=iso_md,
    )
    assert "umlaut_gap" in _ids(_eval(ctx_iso), "warn")


def test_inline_math_displaced_masked_prose_no_false_positive() -> None:
    ok_md = "Then $x$ in $S$ and $y$ is not zero, or $z$ is positive."
    ctx = PageContext(pdf_text="ok", parsed_text=ok_md, parsed_md=ok_md)
    assert "inline_math_displaced" not in _ids(_eval(ctx))


def test_composite_grade_caps_on_severe_findings() -> None:
    res = compute_composite_grade(
        [
            {"page_no": 1, "findings": [{"rule_id": "runaway", "severity": "warn"}]},
            {"page_no": 2, "findings": [{"rule_id": "html_table_shape", "severity": "warn"}]},
        ],
        raw_doc_grade="EXCELLENT",
    )
    assert res["grade"] == "FAIR"
    assert res["severe_pages"] == 2


def test_severity_override_via_profile() -> None:
    prof = GuardProfile(raw={"rules": {"severity_overrides": {"runaway": "info"}}})
    ctx = PageContext(pdf_text="ok", parsed_text="ok", parsed_md="$$" + ("\\\\ " * 25) + "$$")
    assert "runaway" in _ids(_eval(ctx, profile=prof), "info")


def test_inline_math_flattened_ignores_ipa_slash_integral_but_flags_real_math() -> None:
    # Negative: IPA phonetic transcription using lookalike '∫'
    ipa_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md="carte blanche /,ka:(r)t 'bla:nt∫/ 72\nsheep /∫i:p/ 10",
    )
    assert "inline_math_flattened" not in _ids(_eval(ipa_ctx))

    # Positive: real integral operator in prose (including surrounded by spaced slashes)
    math_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md="We compute ∫ f(x) dx over the interval.",
    )
    assert "inline_math_flattened" in _ids(_eval(math_ctx))

    spaced_slash_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md="a / ∫ f(x) dx / b",
    )
    assert "inline_math_flattened" in _ids(_eval(spaced_slash_ctx))


def test_inline_math_displaced_ignores_fill_in_blank_ellipses_but_flags_real_gaps() -> None:
    # Negative: fill-in-the-blank ellipses and normal English "and is ..." clauses
    blank_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md=(
            "1. Complete the phrase with ....\n"
            "2. Compare A to ...... tables.\n"
            "This function is called CDF and is hence useful, and is called everywhere."
        ),
    )
    assert "inline_math_displaced" not in _ids(_eval(blank_ctx))

    # Positive: genuine grammar slot gaps before single punctuation
    gap_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        parsed_md="This holds for , and converges with .",
    )
    assert "inline_math_displaced" in _ids(_eval(gap_ctx))


def test_empty_page_skips_verified_blank_source_pdf(tmp_path) -> None:
    from pypdf import PdfWriter
    from pdf_parse_guard.cli import _is_pdf_blank

    blank_src = PageContext(has_pdf=True, source_is_blank=True, parsed_md="", parsed_text="")
    assert "empty_page" not in _ids(_eval(blank_src))

    failed_parse = PageContext(has_pdf=True, source_is_blank=False, parsed_md="", parsed_text="")
    assert "empty_page" in _ids(_eval(failed_parse), "warn")

    # End-to-end check on a real rendered blank PDF (guards against ctypes/memoryview quirks)
    blank_pdf = tmp_path / "blank.pdf"
    w = PdfWriter()
    w.add_blank_page(width=300, height=400)
    with blank_pdf.open("wb") as f:
        w.write(f)
    assert _is_pdf_blank(blank_pdf) is True


def test_html_table_grouped_colspan_header_not_flagged_as_empty_header() -> None:
    grouped = (
        "<table>"
        "<tr><td colspan='3'></td><td colspan='2'>Indexes</td></tr>"
        "<tr><td>Obs</td><td>129</td><td>df</td><td>g</td><td>1.22</td></tr>"
        "</table>"
    )
    assert "html_table_shape" not in _ids(_eval(PageContext(pdf_text="ok", parsed_text="ok", parsed_md=grouped)))

    plain_empty = (
        "<table>"
        "<tr><td>A</td><td></td><td></td></tr>"
        "<tr><td>1</td><td>2</td><td>3</td></tr>"
        "</table>"
    )
    assert "html_table_shape" in _ids(_eval(PageContext(pdf_text="ok", parsed_text="ok", parsed_md=plain_empty)), "warn")


def test_default_profile_disables_inline_math_and_umlaut_rules_for_dictionary() -> None:
    from pdf_parse_guard.config import load_profile

    prof = load_profile()
    ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        lang_profile="multi",
        genre="dictionary",
        parsed_md="We compute ∫ f(x) dx for , and converges with . local örtlich",
    )
    ids = _ids(_eval(ctx, profile=prof))
    assert "inline_math_flattened" not in ids
    assert "inline_math_displaced" not in ids
    assert "umlaut_gap" not in ids

    # Child genre inherits disablement unless re-enabled
    child_prof = GuardProfile(
        raw={
            **prof.raw,
            "genres": {**prof.raw["genres"], "math_dict": {"extends": "dictionary"}},
            "rules": {
                **prof.raw["rules"],
                "genre_enabled": {"math_dict": ["inline_math_flattened"]},
            },
        }
    )
    child_ctx = PageContext(
        pdf_text="ok",
        parsed_text="ok",
        genre="math_dict",
        parsed_md="We compute ∫ f(x) dx for , and converges with .",
    )
    child_ids = _ids(_eval(child_ctx, profile=child_prof))
    assert "inline_math_flattened" in child_ids
    assert "inline_math_displaced" not in child_ids
