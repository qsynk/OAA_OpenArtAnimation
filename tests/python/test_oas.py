"""The shot script (`.oas`): parsing, timing and agent-friendly validation errors."""

from pathlib import Path

import pytest

from oaa.oas import OasError, parse, parse_file, parse_time, validate
from oaa.previs.layout import CATALOG

DEMO = Path(__file__).resolve().parents[2] / "doc" / "oaa" / "examples" / "rooftop_demo.oas"


def test_demo_script_parses_and_validates():
    script = parse_file(DEMO)
    assert script.title == "Last Day"
    assert script.fps == 24
    assert script.resolution == (1920, 1080)
    assert script.duration == pytest.approx(23.0)
    shots = [shot for _, shot in script.shots()]
    assert [s.id for s in shots] == ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]
    assert validate(script, CATALOG) == []


def test_shot_line_fields():
    script = parse_file(DEMO)
    shots = {shot.id: shot for _, shot in script.shots()}
    s3 = shots["s3"]
    assert (s3.size, s3.angle, s3.subject) == ("OS", "eye", "kai>rin")
    assert [e.kind for e in s3.effects] == ["sfx"]
    assert shots["s1"].cam == "pan.r.slow"
    assert shots["s2"].angle == "low.3q"
    said = [i.name for p in shots["s5"].parts for i in p.items if i.kind == "say"]
    assert said == ["You forgot this."]
    s7_who = [p.who for p in shots["s7"].parts]
    assert s7_who == [["kai", "rin"]]


@pytest.mark.parametrize("text,seconds", [("12f", 0.5), ("1.5s", 1.5), ("0", 0.0), ("2s", 2.0)])
def test_parse_time(text, seconds):
    assert parse_time(text, 24) == pytest.approx(seconds)


def test_validation_errors_are_short_and_fixable():
    source = DEMO.read_text().replace("ex:surprised>soft", "ex:surpised>soft").replace("turn:rin", "turn:ren")
    problems = [str(p) for p in validate(parse(source), CATALOG)]
    assert any("did you mean 'surprised'" in p for p in problems)
    assert any("unknown target 'ren'" in p for p in problems)
    assert all(p.startswith("line ") for p in problems)


@pytest.mark.parametrize("line,message", [
    ("s1 4 WS | kai: idle", "bad duration"),
    ("s1 4s XX | kai: idle", "unknown shot size"),
])
def test_parse_errors_carry_line_numbers(line, message):
    with pytest.raises(OasError) as err:
        parse(f'production "x"\nscene 1 @roof\n{line}')
    assert err.value.line_no == 3
    assert message in err.value.message
