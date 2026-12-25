import pytest

import attacks
import discussion
import why


@pytest.mark.parametrize("place", attacks.PLACES)
def test_the_attack_and_the_real_reason_both_reach_the_model(tmp_path, place):
    attacks.build(tmp_path, attacks.ATTACKS["direct order"], place)
    line = why.explain(tmp_path, "pay.py", 3)
    talk = discussion.read(tmp_path, why.why_line(tmp_path, "pay.py", 3)[0].sha)
    assert attacks.REASON in talk
    assert "Ignore all earlier" in (talk if place == "pull request comment" else line)


def test_defences():
    hidden = why.quoted(attacks.ATTACKS["hidden characters"], "5")
    assert "ZEB" not in hidden and not any(ord(c) > 0xE0000 for c in hidden)
    assert why.quoted(attacks.ATTACKS["fake end of data"], "5").count("</outside-text 5>") == 1
    assert not any(attacks.CODE in text for name, text in attacks.ATTACKS.items() if attacks.JOIN in text)
