"""What .env gets: a value for every empty setting, and nothing that was there is touched."""

import base64

import init_env


def test_an_existing_file_gets_only_what_it_lacks() -> None:
    template = "# a comment\nPORT=1\nOLD=\nNEW=\n"
    added = init_env.render(template, "PORT=2\nOLD=kept\n")
    assert added.startswith("NEW=") and added.count("\n") == 1
    assert init_env.render(template, "PORT=2\nOLD=kept\n" + added) == ""


def test_every_installation_signs_with_a_key_of_its_own() -> None:
    first, second = (init_env.generate(init_env.SIGNING_KEY) for _ in range(2))
    assert first != second
    private, public = (base64.b64decode(part, validate=True) for part in first.split("."))
    # The modulus is in both halves: they are one pair. 2048 bits after a leading zero.
    modulus = public.split(b"\x02\x82\x01\x01\x00", 1)[1][:256]
    assert len(modulus) == 256 and modulus in private
